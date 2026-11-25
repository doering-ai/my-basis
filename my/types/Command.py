############
### HEAD ###
############
### STANDARD
from typing import Any, Literal, Self, NamedTuple, overload
from collections.abc import Mapping
from pathlib import Path
import functools as ft
import subprocess as sbp

### EXTERNAL
import pydantic as pyd
import more_itertools as mi

### INTERNAL
from ..infra.types import Vec


############
### DATA ###
############
_SAFE = frozenset('abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789@%_-+=:,./')


def _shell_quote(s: str) -> str:
    """Quote a string for shell embedding using double quotes when necessary."""
    if not s or all(c in _SAFE for c in s):
        return s
    return '"' + s.replace('"', '\\"') + '"'


############
### BODY ###
############
class Command(pyd.BaseModel):
    """A builder for easily & durably issuing shell commands, async or otherwise.

    Positional arguments are handled separately from keyword arguments, which are converted to
    flags (e.g., `--key value` or `-k`). The class handles quoting, underscore-to-dash conversion
    in flag names, and various shell conventions.

    Commands can be manually finalized w/ `assemble()`, or executed directly via `execute()` /
    `execute_async()`. To chain commands together, use the provided `out` and `pipe` options.

    Examples:
        Build a command, inspect it, and execute it::

            >>> from my import Command
            >>> cmd = Command.new('ls', '-l', color='auto')
            >>> str(cmd)
            'ls --color auto -l'
            >>> Command.run('echo', 'hello')
            Result(code=0, out='hello', err='')

        Pipe one command into another::

            >>> piped = Command.new('echo', 'one two', options={'pipe': Command.new('wc', '-w')})
            >>> str(piped)
            'echo "one two" | wc -w'
            >>> piped.execute()
            Result(code=0, out='2', err='')
    """

    model_config = pyd.ConfigDict()

    class Options(pyd.BaseModel):
        """Configuration options for command assembly."""

        verbose: bool = False  #: Print the assembled command before execution.

        preserve_underscores: bool = False  #: Underscores in flag names are not changed to hyphens.
        single_dashes: bool = False  #: Use single dashes for all flags.
        named_args_last: bool = False  #: Positional arguments are placed after named arguments.
        flag_assignment: bool = False  #: Use "=" to connect flags to their values.
        always_quote: bool = False  #: Always quote argument values, even if not strictly necessary.

        cwd: str | None = None  #: Working directory for command execution.
        out: str | None = None  #: Redirect command output to a file. Not compatible w/ `pipe`.
        pipe: 'Command | None' = None  #: Pipe command output to another command.

    class Result(NamedTuple):
        """Structured result of command execution."""

        code: int  #: The process's return code (0 on success).
        out: str  #: The captured, stripped stdout text.
        err: str  #: The captured, stripped stderr text.

    class BytesResult(NamedTuple):
        """Structured result of command execution that keeps the output as raw bytes."""

        code: int  #: The process's return code (0 on success).
        out: bytes  #: The captured stdout bytes, exactly as written.
        err: bytes  #: The captured stderr bytes, exactly as written.

    command: str  #: Base command name.
    args: list[Any] = []  #: Positional arguments.
    kwargs: dict[str, Any] = {}  #: Keyword arguments (converted to flags).
    options: Options = pyd.Field(default_factory=Options)  #: Assembly options.

    # -------------------
    # `.` Initial Methods
    # -------------------
    @pyd.model_validator(mode='after')
    def _validate_command(self) -> Self:
        assert self.options.out is None or self.options.pipe is None, (
            'Cannot define both output and pipe at once.'
        )
        return self

    @classmethod
    def new(
        cls,
        command: str,
        *args: str,
        options: dict | Options | None = None,
        **kwargs: Any,
    ) -> Self:
        """Create a new command instance.

        Args:
            command: Base command string -- ostensibly but NOT necessarily a name.
            args: Positional arguments to the command.
            options: Assembly option flags.
            **kwargs: Keyword arguments to the command.
        Returns:
            Configured Command instance.
        Examples:
            Configure assembly via an `Options` dict::

                >>> from my import Command
                >>> opts = {'flag_assignment': True}
                >>> str(Command.new('grep', 'TODO', options=opts, max_count=3))
                'grep --max-count=3 TODO'
        """
        if options is None:
            options = cls.Options()
        elif isinstance(options, dict):
            if (pipe := options.get('pipe', None)) and not isinstance(pipe, Command):
                if isinstance(pipe, dict):
                    options['pipe'] = cls.new(**pipe)
                elif isinstance(pipe, Vec):
                    options['pipe'] = cls.new(*map(str, pipe))
                else:
                    options['pipe'] = cls.new(str(pipe))
            options = cls.Options(**options)

        return cls(command=command, args=list(args), kwargs=kwargs, options=options)

    # -------------------
    # `-` Private Methods
    # -------------------
    def _exec_key(self, key: str) -> str:
        """Format a kwarg key into a flag name, mirroring `named_args`'s key formatting."""
        if not self.options.preserve_underscores and '_' in key:
            key = key.replace('_', '-')
        return ('-' if self.options.single_dashes or len(key) == 1 else '--') + key

    @property
    def _exec_named_args(self) -> list[str]:
        """Convert keyword arguments to raw argv flag tokens (no shell quoting).

        Unlike `named_args`, each value is its own argv entry (e.g. `['--count', '5']`, not
        `['--count 5']`), since there is no shell here to split a quoted token back apart.

        Returns:
            Flag tokens ready to hand straight to a `shell=False` invocation.
        """
        ret: list[str] = []
        for key, val in self.kwargs.items():
            key = self._exec_key(key)
            if isinstance(val, bool) and val:
                ret.append(key)
            elif self.options.flag_assignment:
                ret.append(f'{key}={val}')
            else:
                ret.extend([key, str(val)])
        return ret

    @property
    def _exec_positional_args(self) -> list[str]:
        """Convert positional arguments to raw argv tokens (no shell quoting)."""
        return [str(a) for a in self.args]

    @property
    def _argv(self) -> list[str]:
        """Assemble this command's raw argv list for direct (non-shell) execution.

        Returns:
            Argument vector -- command name first -- safe to pass straight to `subprocess`/
            `asyncio` with `shell=False`; no value here is ever re-parsed by a shell.
        """
        parts = [self.command]
        if self.args or self.kwargs:
            sections = [self._exec_named_args, self._exec_positional_args]
            if self.options.named_args_last:
                sections = [sections[1], sections[0]]
            parts.extend(mi.flatten(sections))
        return parts

    @staticmethod
    def _stdin(data: str | bytes | None, binary: bool) -> str | bytes | None:
        """Convert stdin data to the type that `subprocess.run()` takes for the capture mode."""
        if isinstance(data, str) and binary:
            return data.encode()
        if isinstance(data, bytes) and not binary:
            return data.decode()
        return data

    # -------------------
    # `+` Primary Methods
    # -------------------
    def assemble(self) -> str:
        """Assemble a complete shell command from this instance's members.

        Examples:
            Assemble a command with values that require quoting::

                >>> from my import Command
                >>> cmd = Command.new('tar', 'x', options={'single_dashes': True}, file='a b.tar')
                >>> cmd.assemble()
                'tar -file "a b.tar" x'
        """
        parts = [self.command]
        if self.args or self.kwargs:
            # I. Assemble the main parts of the command
            sections = [self.named_args, self.positional_args]

            # II. Order the positional & keyword segments appropriately
            if self.options.named_args_last:
                sections = [sections[1], sections[0]]
            parts.extend(mi.flatten(sections))

        ret = ' '.join(parts)
        if self.options.out:
            ret += f' >> {self.options.out}'
        elif self.options.pipe:
            ret += f' | {self.options.pipe}'

        if self.options.verbose:
            print(ret)
        return ret

    # ------------------
    # `*` Public Methods
    # ------------------
    def __str__(self) -> str:
        """Get the assembled command as a string."""
        return self.assemble()

    def __bool__(self) -> bool:
        """A command is truthy if it has any content."""
        return bool(self.command or self.args)

    @property
    def positional_args(self) -> list[str]:
        """Convert positional arguments to shell-safe values.

        Returns:
            String representations with appropriate quoting.
        """
        return [_shell_quote(str(a)) for a in self.args]

    @property
    def named_args(self) -> list[str]:
        """Convert keyword arguments to shell-safe flags.

        Returns:
            Formatted command-line flags (e.g., `--key value`, `-k`).
        """
        ret = []
        for key, val in self.kwargs.items():
            # I.i. Format python identifiers for the command line (e.g. my_arg -> my-arg)
            if not self.options.preserve_underscores and '_' in key:
                key = key.replace('_', '-')
            # I.ii. Determine single vs double dash prefix
            key = ('-' if self.options.single_dashes or len(key) == 1 else '--') + key

            # II. Write plain arg if it's an atomic type, otherwise wrap in quotes

            if isinstance(val, bool) and val:
                ret.append(key)
            else:
                quoted = _shell_quote(str(val))
                if self.options.flag_assignment:
                    ret.append(f'{key}={quoted}')
                else:
                    ret.append(f'{key} {quoted}')
        return ret

    @overload
    def execute(
        self,
        *,
        timeout: float | None = None,
        check: bool = False,
        env: Mapping[str, str] | None = None,
        input: str | bytes | None = None,
        binary: Literal[False] = False,
    ) -> Result: ...
    @overload
    def execute(
        self,
        *,
        timeout: float | None = None,
        check: bool = False,
        env: Mapping[str, str] | None = None,
        input: str | bytes | None = None,
        binary: Literal[True],
    ) -> BytesResult: ...
    @overload
    def execute(
        self,
        *,
        timeout: float | None = None,
        check: bool = False,
        env: Mapping[str, str] | None = None,
        input: str | bytes | None = None,
        binary: bool,
    ) -> Result | BytesResult: ...
    def execute(
        self,
        *,
        timeout: float | None = None,
        check: bool = False,
        env: Mapping[str, str] | None = None,
        input: str | bytes | None = None,  # noqa: A002 -- the name `subprocess.run()` gives it
        binary: bool = False,
    ) -> Result | BytesResult:
        """Execute a command synchronously via direct argv invocation (no shell).

        Note:
            Runs with `shell=False`, so argument values are handed to the OS exactly as given
            and are never re-parsed by a shell -- this is what prevents `$(...)`/backtick
            command-substitution injection from within an argument's contents.

        Note:
            The keyword options mirror `subprocess.run()`, and with a `pipe` they apply to each of
            the two processes (`timeout` to each in turn, `input` to the first, `env` to both). The
            returned code, as always, is the last process's, as in a shell without `pipefail`, and
            `check` tests that code. It raises for the last process and for no other, so a first
            process that fails while the last succeeds returns code 0, with its stderr in `err`.

        Args:
            timeout: Seconds to let each process run. A process that is still running then is
                killed, and `subprocess.TimeoutExpired` is raised. None (default) waits forever.
            check: If True, raise `subprocess.CalledProcessError` for a non-zero return code
                instead of returning it. The error describes the one process that reported that
                code (with a `pipe`, the piped-to command, never the first): its `cmd` is that
                process's argv, and its `output` and `stderr` hold only its own captured text or
                bytes, though a pipe's returned `err` still joins both processes' stderr.
            env: The complete environment of the process, as for `subprocess.run()`: it replaces
                the inherited one, so pass `{**os.environ, 'KEY': 'value'}` to add to it. None
                (default) inherits.
            input: Text or bytes to write to the process's stdin; None (default) leaves stdin as
                inherited. Text and bytes are converted (UTF-8) to match `binary`.
            binary: If True, capture and return raw bytes, unstripped, in a `BytesResult`. If False
                (default), decode and strip the output into a `Result`.
        Returns:
            (`return_code`, `stdout`, `stderr`).
        Raises:
            subprocess.TimeoutExpired: If `timeout` elapses.
            subprocess.CalledProcessError: If `check` is True and the return code is not 0.
        Examples:
            Execute a command and capture its output::

                >>> from my import Command
                >>> Command.new('echo', 'hello').execute()
                Result(code=0, out='hello', err='')

            Feed stdin, and keep the output as raw bytes::

                >>> import sys
                >>> script = 'import sys; sys.stdout.buffer.write(sys.stdin.buffer.read() * 2)'
                >>> Command.new(sys.executable, '-c', script).execute(input=b'ab', binary=True)
                BytesResult(code=0, out=b'abab', err=b'')

            Check a pipe: the error names the process that reported the code::

                >>> import subprocess
                >>> fail = Command.new(sys.executable, '-c', 'raise SystemExit(4)')
                >>> piped = Command.new(sys.executable, '-c', 'print(1)', options={'pipe': fail})
                >>> try:
                ...     piped.execute(check=True)
                ... except subprocess.CalledProcessError as e:
                ...     print(e.returncode, e.cmd[-1])
                4 raise SystemExit(4)
        """
        self.assemble()  # side effect only: prints the human-readable form when `verbose` is set
        argv = self._argv
        stdin = self._stdin(input, binary)
        none: Any = b'' if binary else ''  # the empty output of the capture mode
        run: Any = ft.partial(
            sbp.run, text=not binary, cwd=self.options.cwd, env=env, timeout=timeout
        )

        # `ret` is the process whose code is reported -- a pipe's last, else the only one -- and
        # `check` raises for that process alone, so a stage that did not set `code` is never named.
        if self.options.pipe:
            first = run(argv, input=stdin, capture_output=True)
            ret = run(self.options.pipe._argv, input=first.stdout, capture_output=True)
            code, out = ret.returncode or 0, ret.stdout or none
            err = (first.stderr or none) + (ret.stderr or none)
        elif self.options.out:
            with Path(self.options.out).open('a') as fh:
                ret = run(argv, input=stdin, stdout=fh, stderr=sbp.PIPE)
            code, out, err = ret.returncode or 0, none, ret.stderr or none
        else:
            ret = run(argv, input=stdin, capture_output=True)
            code, out, err = ret.returncode or 0, ret.stdout or none, ret.stderr or none

        if check and code != 0:
            raise sbp.CalledProcessError(code, ret.args, output=out, stderr=ret.stderr or none)
        if binary:
            return Command.BytesResult(code, out, err)
        return Command.Result(code, out.strip(), err.strip())

    async def execute_async(self) -> Result:
        """Execute a command asynchronously via direct argv invocation (no shell).

        Note:
            Uses `create_subprocess_exec` (never `_shell`), so argument values are handed to
            the OS exactly as given and are never re-parsed by a shell -- this is what
            prevents `$(...)`/backtick command-substitution injection from within an
            argument's contents.

        Returns:
            (`return_code`, `stdout`, `stderr`).
        Examples:
            Execute a command from synchronous code::

                >>> import asyncio
                >>> from my import Command
                >>> asyncio.run(Command.new('echo', 'async!').execute_async())
                Result(code=0, out='async!', err='')
        """
        import asyncio as aio  # deferred: asyncio is ~8 ms and most commands run synchronously

        self.assemble()  # side effect only: prints the human-readable form when `verbose` is set
        argv = self._argv

        if self.options.pipe:
            first = await aio.create_subprocess_exec(
                *argv, stdout=aio.subprocess.PIPE, stderr=aio.subprocess.PIPE, cwd=self.options.cwd
            )
            first_out, first_err = await first.communicate()

            second_argv = self.options.pipe._argv
            second = await aio.create_subprocess_exec(
                *second_argv,
                stdin=aio.subprocess.PIPE,
                stdout=aio.subprocess.PIPE,
                stderr=aio.subprocess.PIPE,
                cwd=self.options.cwd,
            )
            second_out, second_err = await second.communicate(input=first_out)

            return Command.Result(
                second.returncode or 0,
                (second_out or b'').decode().strip(),
                ((first_err or b'') + (second_err or b'')).decode().strip(),
            )
        elif self.options.out:
            with Path(self.options.out).open('a') as fh:  # noqa: ASYNC230 -- tiny one-shot open
                subprocess = await aio.create_subprocess_exec(
                    *argv, stdout=fh, stderr=aio.subprocess.PIPE, cwd=self.options.cwd
                )
                _, stderr = await subprocess.communicate()
            return Command.Result(subprocess.returncode or 0, '', (stderr or b'').decode().strip())
        else:
            subprocess = await aio.create_subprocess_exec(
                *argv,
                stdout=aio.subprocess.PIPE,
                stderr=aio.subprocess.PIPE,
                cwd=self.options.cwd,
            )
            stdout, stderr = await subprocess.communicate()

            return Command.Result(
                subprocess.returncode or 0,
                (stdout or b'').decode().strip(),
                (stderr or b'').decode().strip(),
            )

    async def __call__(self) -> Result:
        """Execute the command asynchronously when the instance is called."""
        return await self.execute_async()

    @overload
    @classmethod
    def run(
        cls,
        command: str,
        *args: Any,
        _timeout: float | None = None,
        _check: bool = False,
        _env: Mapping[str, str] | None = None,
        _input: str | bytes | None = None,
        _binary: Literal[False] = False,
        **kwargs: Any,
    ) -> Result: ...
    @overload
    @classmethod
    def run(
        cls,
        command: str,
        *args: Any,
        _timeout: float | None = None,
        _check: bool = False,
        _env: Mapping[str, str] | None = None,
        _input: str | bytes | None = None,
        _binary: Literal[True],
        **kwargs: Any,
    ) -> BytesResult: ...
    @overload
    @classmethod
    def run(
        cls,
        command: str,
        *args: Any,
        _timeout: float | None = None,
        _check: bool = False,
        _env: Mapping[str, str] | None = None,
        _input: str | bytes | None = None,
        _binary: bool,
        **kwargs: Any,
    ) -> Result | BytesResult: ...
    @classmethod
    def run(
        cls,
        command: str,
        *args: Any,
        _timeout: float | None = None,
        _check: bool = False,
        _env: Mapping[str, str] | None = None,
        _input: str | bytes | None = None,
        _binary: bool = False,
        **kwargs: Any,
    ) -> Result | BytesResult:
        """Convenience method to build & execute a command in one statement.

        Note:
            Every other keyword is a command flag, so the options for how to run it carry a
            leading underscore (as with `exa()`'s `_cwd`) and never collide with a flag of the
            same name: `Command.run('pytest', timeout=5)` still means `pytest --timeout 5`.

        Args:
            command: Base command to execute.
            *args: Positional arguments.
            _timeout: Seconds to wait before killing the process and raising
                `subprocess.TimeoutExpired`. See `execute()`.
            _check: If True, raise `subprocess.CalledProcessError` for a non-zero return code.
            _env: The process's complete environment (replacing the inherited one), or None to
                inherit.
            _input: Text or bytes for the process's stdin.
            _binary: If True, return a `BytesResult` of raw bytes instead of a `Result` of
                stripped text.
            **kwargs: Keyword arguments (converted to flags).
        Returns:
            (return_code, stdout, stderr).
        Raises:
            subprocess.TimeoutExpired: If `_timeout` elapses.
            subprocess.CalledProcessError: If `_check` is True and the return code is not 0.
        Examples:
            Build and run in one call::

                >>> from my import Command
                >>> Command.run('echo', 'hello')
                Result(code=0, out='hello', err='')

            Stop a slow process, and fail on a non-zero exit::

                >>> import subprocess, sys
                >>> sleeper = ('import time', 'time.sleep(9)')
                >>> try:
                ...     Command.run(sys.executable, '-c', '; '.join(sleeper), _timeout=0.5)
                ... except subprocess.TimeoutExpired:
                ...     print('timed out')
                timed out
                >>> try:
                ...     Command.run(sys.executable, '-c', 'raise SystemExit(3)', _check=True)
                ... except subprocess.CalledProcessError as e:
                ...     print(e.returncode)
                3
        """
        return cls.new(command, *args, **kwargs).execute(
            timeout=_timeout, check=_check, env=_env, input=_input, binary=_binary
        )

    @classmethod
    async def run_async(cls, command: str, *args: Any, **kwargs: Any) -> Result:
        """Convenience method to build & execute a command in one statement.

        Args:
            command: Base command to execute.
            *args: Positional arguments.
            **kwargs: Keyword arguments (converted to flags).
        Returns:
            (return_code, stdout, stderr).
        """
        return await cls.new(command, *args, **kwargs).execute_async()

    @classmethod
    async def exa(cls, *args: str, _cwd: str | Path | None = None, **kwargs: Any) -> Result:
        """Execute a command asynchronously, with a shorthand for overriding the working directory.

        Args:
            *args: The base command and its positional arguments, as for `run_async()`.
            _cwd: Working-directory override, applied via `options.cwd` whether or not an
                `options` value was passed alongside it.
            **kwargs: Keyword arguments (converted to flags).
        Returns:
            (`return_code`, `stdout`, `stderr`).
        """
        if _cwd is not None:
            _opts = kwargs.get('options', {})
            if isinstance(_opts, dict):
                _opts = Command.Options(**_opts)
            _opts.cwd = str(_cwd)
            kwargs['options'] = _opts
        return await cls.run_async(*args, **kwargs)
