############
### HEAD ###
############
### STANDARD
from typing import Any
import subprocess as sbp
import sys

### EXTERNAL
import pydantic as pyd
import pytest as pyt

### INTERNAL
from my.types import Command

############
### DATA ###
############
cls = Command

#: Child programs, run as `sys.executable -c <script>`, so no test depends on a tool on `PATH`.
ECHO_STDIN = 'import sys; sys.stdout.buffer.write(sys.stdin.buffer.read())'
UPPER_STDIN = 'import sys; sys.stdout.write(sys.stdin.read().upper())'
PRINT_ENV = 'import os; print(os.environ.get("MY_PROBE"), os.environ.get("MY_INHERITED"))'
PRINT_ARGV = 'import sys; print(sys.argv[1:])'
SLEEP = 'import time; time.sleep(30)'
FAIL = 'import sys; sys.stderr.write("bad\\n"); sys.stdout.write("partial\\n"); sys.exit(3)'
WRITE_RAW = (
    'import sys; sys.stdout.buffer.write(b" \\xff\\x00 x\\n"); sys.stderr.buffer.write(b"e\\n")'
)


def stage(tag: str, code: int) -> str:
    """A child script that prints `tag` to stdout and to stderr, then exits with `code`."""
    return f'import sys; print("{tag}"); print("{tag}", file=sys.stderr); sys.exit({code})'


def hung(tag: str) -> str:
    """A child script that overruns any timeout, its `tag` a comment that tells it apart."""
    return f'{SLEEP}  # {tag}'


def argv(script: str) -> list[str]:
    """The argv that a `sys.executable -c` child of `script` is started with."""
    return [sys.executable, '-c', script]


def pipe(first: str, last: str) -> Command:
    """The command `first | last`, each a `sys.executable -c` child."""
    return cls.new(*argv(first), options=dict(pipe=cls.new(*argv(last))))


############
### BODY ###
############
class TestCommand:
    # -------------------
    # `.` Initial Methods
    # -------------------
    @pyt.mark.parametrize(
        'command, args, kwargs, expected',
        [
            ('ls', [], {}, 'ls'),
            ('ls', ['/tmp'], {}, 'ls /tmp'),
            ('git', ['status'], {}, 'git status'),
            ('echo', ['hello world'], {}, 'echo "hello world"'),
            ('echo', ['hello', 'world'], {}, 'echo hello world'),
            ('ls', [], {'l': True}, 'ls -l'),
            ('ls', [], {'all': True}, 'ls --all'),
            ('git', ['commit'], {'m': 'test message'}, 'git -m "test message" commit'),
            ('pytest', [], {'verbose': True, 'cov': True}, 'pytest --verbose --cov'),
            (
                'cmd',
                [],
                dict(key_0='v0', options=dict(out='outfile.txt')),
                'cmd --key-0 v0 >> outfile.txt',
            ),
            (
                'cmd',
                ['v1'],
                dict(key_0='v0', options=dict(pipe='echo')),
                'cmd --key-0 v0 v1 | echo',
            ),
            (
                'cmd',
                [],
                dict(options=dict(pipe=['grep', 5])),
                'cmd | grep 5',
            ),
            (
                'cmd',
                ['v1'],
                dict(key_0='v0', options=dict(named_args_last=True)),
                'cmd v1 --key-0 v0',
            ),
            (
                'cmd',
                ['v1'],
                dict(key_0='v0', options=dict(single_dashes=True)),
                'cmd -key-0 v0 v1',
            ),
            (
                'cmd',
                ['v1'],
                dict(key_0='v0', options=dict(preserve_underscores=True)),
                'cmd --key_0 v0 v1',
            ),
            (
                'cmd',
                ['v1'],
                dict(key_0='v0', options=dict(flag_assignment=True)),
                'cmd --key-0=v0 v1',
            ),
        ],
    )
    def test_new(self, command: str, args: list[str], kwargs: dict, expected: str):
        cmd = cls.new(command, *args, **kwargs)
        assert cmd.assemble() == expected

    def test_validate_command(self):
        """Test that defining both out and pipe raises validation error."""
        with pyt.raises(pyd.ValidationError):
            cls.new(command='ls', options=dict(out='/tmp/out.txt', pipe=cls(command='grep')))

    # -------------------
    # `-` Private Methods
    # -------------------
    @pyt.mark.parametrize(
        'args, expected',
        [
            (['hello world'], ['"hello world"']),
            (['test'], ['test']),
            ([123], ['123']),
            ([3.14], ['3.14']),
            (['test', 123, 'hello world'], ['test', '123', '"hello world"']),
            (['already "\' quoted'], ['"already \\"\' quoted"']),
            ([], []),
        ],
    )
    def test_positional_args(self, args: list[Any], expected: list[str]):
        cmd = cls(command='test', args=args)
        assert cmd.positional_args == expected

    @pyt.mark.parametrize(
        'kwargs, expected',
        [
            # Boolean flags
            ({'verbose': True}, ['--verbose']),
            ({'v': True}, ['-v']),
            # Numeric values
            ({'count': 5}, ['--count 5']),
            ({'timeout': 3.5}, ['--timeout 3.5']),
            # String values
            ({'message': 'test'}, ['--message test']),
            ({'msg': 'hello world'}, ['--msg "hello world"']),
            # Underscore conversion
            ({'my_arg': 'value'}, ['--my-arg value']),
            # Mixed
            ({'v': True, 'count': 10}, ['-v', '--count 10']),
            # Values with quotes
            ({'msg': 'say "\'gday!"'}, ['--msg "say \\"\'gday!\\""']),
            ({'msg': "it's nice"}, ['--msg "it\'s nice"']),
            # Empty dict
            ({}, []),
        ],
    )
    def test_named_args(self, kwargs: dict[str, Any], expected: list[str]):
        cmd = cls(command='test', kwargs=kwargs)
        result = cmd.named_args
        # Sort both lists since dict ordering might vary
        assert sorted(result) == sorted(expected)

    # -------------------
    # `+` Primary Methods
    # -------------------
    @pyt.mark.parametrize(
        'command, args, kwargs, expected',
        [
            ('ls', [], {}, 'ls'),
            ('ls', ['/tmp'], {}, 'ls /tmp'),
            ('ls', [], {'l': True}, 'ls -l'),
            ('ls', ['/tmp'], {'l': True}, 'ls -l /tmp'),
            ('git', ['commit'], {'m': 'my message'}, 'git -m "my message" commit'),
            ('echo', ['hello', 'world'], {}, 'echo hello world'),
        ],
    )
    def test_assemble(self, command: str, args: list, kwargs: dict, expected: str):
        cmd = cls(command=command, args=args, kwargs=kwargs)
        assert cmd.assemble() == expected

    # ------------------
    # `*` Public Methods
    # ------------------
    def test_execute(self):
        """Test basic command execution."""
        cmd = cls.new('echo', 'hello')
        code, stdout, stderr = cmd.execute()
        assert code == 0
        assert 'hello' in stdout
        assert stderr == ''

    def test_execute__with_error(self):
        """Test command that produces stderr."""
        cmd = cls.new('ls', '/nonexistent_directory_12345')
        code, _, stderr = cmd.execute()
        assert code != 0
        assert stderr != ''

    def test_execute__no_shell_injection(self, tmp_path):
        """A `$(...)` command substitution in an argument must NOT be executed by a shell.

        Regression test for a shell-injection RCE: `execute()` used to assemble a shell
        string (via the unsafe `_shell_quote`) and run it with `shell=True`, so an argument
        like `$(touch marker)` would execute the embedded command. It must now reach the
        child process purely as an argv value.
        """
        marker = tmp_path / 'marker'
        cmd = cls.new('echo', f'$(touch {marker})')
        code, stdout, _ = cmd.execute()
        assert code == 0
        assert not marker.exists()
        assert str(marker) in stdout

    @pyt.mark.asyncio
    async def test_execute_async(self):
        """Test async command execution."""
        cmd = cls.new('echo', 'hello async')
        code, stdout, stderr = await cmd.execute_async()
        assert code == 0
        assert 'hello async' in stdout
        assert stderr == ''

    @pyt.mark.asyncio
    async def test_execute_async__with_error(self):
        """Test async command with error."""
        cmd = cls.new('ls', '/nonexistent_directory_12345')
        code, _, stderr = await cmd.execute_async()
        assert code != 0
        assert stderr != ''

    @pyt.mark.asyncio
    async def test_execute_async__no_shell_injection(self, tmp_path):
        """Async counterpart of `test_execute__no_shell_injection`.

        Regression test for a shell-injection RCE: `execute_async()` used to run the
        assembled shell string via `create_subprocess_shell(..., shell=True)`. It must now
        use `create_subprocess_exec` so a `$(...)` payload is never handed to a shell.
        """
        marker = tmp_path / 'marker'
        cmd = cls.new('echo', f'$(touch {marker})')
        code, stdout, _ = await cmd.execute_async()
        assert code == 0
        assert not marker.exists()
        assert str(marker) in stdout

    @pyt.mark.asyncio
    async def test_call(self):
        """Test calling the command instance directly."""
        cmd = cls.new('echo', 'test call')
        code, stdout, _ = await cmd()
        assert code == 0
        assert 'test call' in stdout

    def test_run__classmethod(self):
        """Test the run classmethod convenience function."""
        code, stdout, stderr = cls.run('echo', 'test run')
        assert code == 0
        assert 'test run' in stdout
        assert stderr == ''

    @pyt.mark.asyncio
    async def test_run_async__classmethod(self):
        """Test the run_async classmethod convenience function."""
        code, stdout, stderr = await cls.run_async('echo', 'test run async')
        assert code == 0
        assert 'test run async' in stdout
        assert stderr == ''

    @pyt.mark.asyncio
    async def test_exa__cwd_without_options(self, tmp_path):
        """Regression: `_cwd` applies even when no `options` instance accompanies it."""
        code, stdout, _ = await cls.exa('pwd', _cwd=tmp_path)
        assert code == 0
        assert stdout.strip() == str(tmp_path)

    def test_run__with_flags(self):
        """Test run with keyword arguments converted to flags."""
        code, stdout, _ = cls.run('echo', 'test', n=True)
        assert code == 0
        # The -n flag prevents echo from adding a newline, but output should still contain 'test'
        assert 'test' in stdout

    def test_execute__with_pipe(self):
        """Test execute() piping into a second command via native (non-shell) chaining."""
        cmd = cls.new('echo', 'hello world', options=dict(pipe=cls.new('grep', 'world')))
        code, stdout, stderr = cmd.execute()
        assert code == 0
        assert 'hello world' in stdout
        assert stderr == ''

    def test_execute__with_out(self, tmp_path):
        """Test execute() redirecting output to a file via native (non-shell) redirection."""
        outfile = tmp_path / 'out.txt'
        cmd = cls.new('echo', 'to file', options=dict(out=str(outfile)))
        code, stdout, _ = cmd.execute()
        assert code == 0
        assert stdout == ''
        assert 'to file' in outfile.read_text()

    @pyt.mark.asyncio
    async def test_execute_async__with_pipe(self):
        """Test execute_async() piping into a second command via native (non-shell) chaining."""
        cmd = cls.new('echo', 'hello world', options=dict(pipe=cls.new('grep', 'world')))
        code, stdout, stderr = await cmd.execute_async()
        assert code == 0
        assert 'hello world' in stdout
        assert stderr == ''

    @pyt.mark.asyncio
    async def test_execute_async__with_out(self, tmp_path):
        """Test execute_async() redirecting output to a file via native (non-shell) redirect."""
        outfile = tmp_path / 'out.txt'
        cmd = cls.new('echo', 'to file async', options=dict(out=str(outfile)))
        code, stdout, _ = await cmd.execute_async()
        assert code == 0
        assert stdout == ''
        assert 'to file async' in outfile.read_text()

    # ---------------------------------------------------------
    # `run` / `execute` options: input, binary, env, timeout, check
    # ---------------------------------------------------------
    @pyt.mark.parametrize(
        'script, kwargs, expected',
        [
            # Text in, text out (stripped, as ever)
            (ECHO_STDIN, dict(_input='abc\n'), cls.Result(0, 'abc', '')),
            (UPPER_STDIN, dict(_input='abc'), cls.Result(0, 'ABC', '')),
            # Bytes in to a text capture are decoded, str in to a binary one are encoded
            (UPPER_STDIN, dict(_input=b'abc'), cls.Result(0, 'ABC', '')),
            (ECHO_STDIN, dict(_input='é', _binary=True), cls.BytesResult(0, 'é'.encode(), b'')),
            # Bytes out are raw: not decoded, not stripped
            (WRITE_RAW, dict(_binary=True), cls.BytesResult(0, b' \xff\x00 x\n', b'e\n')),
            (
                ECHO_STDIN,
                dict(_input=b'\xff\x00', _binary=True),
                cls.BytesResult(0, b'\xff\x00', b''),
            ),
            # No input given: stdin is untouched and the options are all off
            ('print("hi")', dict(), cls.Result(0, 'hi', '')),
            ('print("hi")', dict(_binary=True), cls.BytesResult(0, b'hi\n', b'')),
            # A failing exit code is returned, not raised, unless `_check` says so
            (FAIL, dict(), cls.Result(3, 'partial', 'bad')),
            (FAIL, dict(_binary=True), cls.BytesResult(3, b'partial\n', b'bad\n')),
            (FAIL, dict(_check=False), cls.Result(3, 'partial', 'bad')),
        ],
    )
    def test_run__options(self, script: str, kwargs: dict[str, Any], expected: tuple):
        """Test `run` feeds stdin, keeps bytes raw, and returns the code unless told to raise."""
        assert cls.run(sys.executable, '-c', script, **kwargs) == expected

    @pyt.mark.parametrize(
        'kwargs, out, err',
        [
            (dict(_check=True), 'partial\n', 'bad\n'),
            (dict(_check=True, _binary=True), b'partial\n', b'bad\n'),
        ],
    )
    def test_run__check(self, kwargs: dict[str, Any], out: str | bytes, err: str | bytes):
        """Test `_check` raises CalledProcessError, raw output attached, for a non-zero exit."""
        with pyt.raises(sbp.CalledProcessError) as info:
            cls.run(sys.executable, '-c', FAIL, **kwargs)
        assert info.value.returncode == 3
        assert info.value.output == out
        assert info.value.stderr == err
        assert info.value.cmd[:2] == [sys.executable, '-c']

    def test_run__check_passes_on_success(self):
        """Test `_check` is silent when the process exits 0."""
        assert cls.run(sys.executable, '-c', 'print(1)', _check=True) == cls.Result(0, '1', '')

    @pyt.mark.parametrize(
        'env, expected',
        [
            # Inherited by default
            (None, 'None yes'),
            # Given in full: replaces the inherited environment, as `subprocess.run` does
            ({'MY_PROBE': 'v'}, 'v None'),
            # Given as an overlay by the caller
            ('overlay', 'v yes'),
        ],
    )
    def test_run__env(self, monkeypatch, env: Any, expected: str):
        """Test `_env` is the whole environment of the process, and None inherits."""
        import os

        monkeypatch.setenv('MY_INHERITED', 'yes')
        monkeypatch.delenv('MY_PROBE', raising=False)
        if env == 'overlay':
            env = {**os.environ, 'MY_PROBE': 'v'}
        code, out, _ = cls.run(sys.executable, '-c', PRINT_ENV, _env=env)
        assert (code, out) == (0, expected)

    def test_run__timeout(self):
        """Test `_timeout` kills a process that overruns it and raises TimeoutExpired."""
        with pyt.raises(sbp.TimeoutExpired) as info:
            cls.run(sys.executable, '-c', SLEEP, _timeout=0.3)
        assert info.value.timeout == 0.3

    def test_run__timeout_not_reached(self):
        """Test a process that finishes within `_timeout` returns as usual."""
        assert cls.run(sys.executable, '-c', 'print(1)', _timeout=30) == cls.Result(0, '1', '')

    def test_run__flags_named_like_options_stay_flags(self):
        """Test `timeout=`, `check=`, `env=` and `input=` are still flags: only `_x` are options."""
        code, out, _ = cls.run(
            sys.executable,
            '-c',
            PRINT_ARGV,
            timeout=5,
            check=True,
            env='x',
            input='y',
            options=dict(named_args_last=True),
        )
        assert code == 0
        assert out == "['--timeout', '5', '--check', '--env', 'x', '--input', 'y']"

    @pyt.mark.parametrize(
        'kwargs, expected',
        [
            (dict(), cls.Result(0, 'AB', '')),
            (dict(binary=True), cls.BytesResult(0, b'AB\n', b'')),
            (dict(input='ab'), cls.Result(0, 'AB', '')),
        ],
    )
    def test_execute__with_pipe_options(self, kwargs: dict[str, Any], expected: tuple):
        """Test the options reach both processes of a pipe: input to the first, binary to both."""
        first = cls.new(sys.executable, '-c', ECHO_STDIN if kwargs.get('input') else 'print("ab")')
        first.options.pipe = cls.new(sys.executable, '-c', UPPER_STDIN)
        assert first.execute(**kwargs) == expected

    def test_execute__pipe_timeout_and_check(self):
        """Test a pipe's second process obeys the timeout, and `check` tests the last code."""
        slow = cls.new(sys.executable, '-c', 'print("x")')
        slow.options.pipe = cls.new(sys.executable, '-c', SLEEP)
        with pyt.raises(sbp.TimeoutExpired):
            slow.execute(timeout=0.5)

        bad = cls.new(sys.executable, '-c', 'print("x")')
        bad.options.pipe = cls.new(sys.executable, '-c', FAIL)
        assert bad.execute().code == 3
        with pyt.raises(sbp.CalledProcessError):
            bad.execute(check=True)

    @pyt.mark.parametrize(
        'first, last, kwargs, code, out, err',
        [
            # The last stage fails: the error is its own, with only its own streams
            (stage('a', 0), stage('b', 3), dict(), 3, 'b\n', 'b\n'),
            (stage('a', 0), stage('b', 3), dict(binary=True), 3, b'b\n', b'b\n'),
            # Both fail: the reported code is the last's, so the error names the last
            (stage('a', 2), stage('b', 5), dict(), 5, 'b\n', 'b\n'),
        ],
    )
    def test_execute__pipe_check_names_failing_stage(
        self, first: str, last: str, kwargs: dict[str, Any], code: int, out: Any, err: Any
    ):
        """Test `check` on a pipe raises for the last process: its argv, code, stdout and stderr."""
        with pyt.raises(sbp.CalledProcessError) as info:
            pipe(first, last).execute(check=True, **kwargs)
        assert info.value.cmd == argv(last)
        assert info.value.returncode == code
        assert info.value.output == out
        assert info.value.stderr == err

    @pyt.mark.parametrize(
        'first, last, kwargs, expected',
        [
            # The first stage fails, the last succeeds: code 0 with or without `check`
            (stage('a', 2), stage('b', 0), dict(), cls.Result(0, 'b', 'a\nb')),
            (stage('a', 2), stage('b', 0), dict(check=True), cls.Result(0, 'b', 'a\nb')),
            (
                stage('a', 2),
                stage('b', 0),
                dict(check=True, binary=True),
                cls.BytesResult(0, b'b\n', b'a\nb\n'),
            ),
            # Without `check` a failing last stage is returned, both stderrs joined, as ever
            (stage('a', 0), stage('b', 3), dict(), cls.Result(3, 'b', 'a\nb')),
            (stage('a', 2), stage('b', 5), dict(), cls.Result(5, 'b', 'a\nb')),
        ],
    )
    def test_execute__pipe_reports_last_code(
        self, first: str, last: str, kwargs: dict[str, Any], expected: tuple
    ):
        """Test a pipe returns the last process's code, and `check` raises for that code only."""
        assert pipe(first, last).execute(**kwargs) == expected

    @pyt.mark.parametrize(
        'first, last, hanging',
        [
            # Either stage may overrun, and the error names the one that did
            (hung('a'), stage('b', 0), hung('a')),
            (stage('a', 0), hung('b'), hung('b')),
        ],
    )
    def test_execute__pipe_timeout_names_stage(self, first: str, last: str, hanging: str):
        """Test a pipe's `TimeoutExpired` carries the argv of the process that overran."""
        with pyt.raises(sbp.TimeoutExpired) as info:
            pipe(first, last).execute(timeout=1)
        assert info.value.cmd == argv(hanging)

    @pyt.mark.parametrize(
        'kwargs, out, err',
        [
            (dict(), '', 'bad\n'),
            (dict(binary=True), b'', b'bad\n'),
        ],
    )
    def test_execute__out_check(self, tmp_path, kwargs: dict[str, Any], out: Any, err: Any):
        """Test `check` on a command that appends to a file names it; its stdout is in the file."""
        outfile = tmp_path / 'out.txt'
        cmd = cls.new(*argv(FAIL), options=dict(out=str(outfile)))
        with pyt.raises(sbp.CalledProcessError) as info:
            cmd.execute(check=True, **kwargs)
        assert info.value.cmd == argv(FAIL)
        assert info.value.returncode == 3
        assert info.value.output == out
        assert info.value.stderr == err
        assert outfile.read_text() == 'partial\n'

    @pyt.mark.parametrize(
        'kwargs, written, expected',
        [
            (dict(input='ab\n'), 'ab\n', cls.Result(0, '', '')),
            (dict(input=b'ab\n', binary=True), 'ab\n', cls.BytesResult(0, b'', b'')),
        ],
    )
    def test_execute__with_out_options(
        self, tmp_path, kwargs: dict[str, Any], written: str, expected: tuple
    ):
        """Test options on a command that appends its output to a file."""
        outfile = tmp_path / 'out.txt'
        cmd = cls.new(sys.executable, '-c', ECHO_STDIN, options=dict(out=str(outfile)))
        assert cmd.execute(**kwargs) == expected
        assert outfile.read_text() == written

    def test_execute__defaults_unchanged(self):
        """Test a bare `execute()` still returns the stripped-text `Result` it always did."""
        result = cls.new(sys.executable, '-c', 'print(" a ")').execute()
        assert isinstance(result, cls.Result)
        assert result == (0, 'a', '')

    # ----------------
    # Edge Cases Tests
    # ----------------
    def test_empty_command(self):
        """Test behavior with minimal command."""
        cmd = cls(command='pwd')
        result = cmd.assemble()
        assert result == 'pwd'
        code, stdout, _ = cmd.execute()
        assert code == 0
        assert stdout  # Should return current directory

    def test_complex_quoting(self):
        """Test handling of complex string quoting scenarios."""
        # String with both single and double quotes
        text = """It's a "complex" string"""
        cmd = cls.new('echo', text)
        code, stdout, _ = cmd.execute()
        assert code == 0
        assert stdout == text

    @pyt.mark.parametrize(
        'command, args, kwargs, options',
        [
            ('git', ['commit'], {'m': 'Initial commit'}, {}),
            ('pytest', [], {'verbose': True, 'cov': True, 'cov_report': 'html'}, {}),
            ('docker', ['run'], {'name': 'test', 'rm': True, 'd': True}, {}),
            ('curl', ['https://example.com'], {'output': 'file.txt', 'silent': True}, {}),
        ],
    )
    def test_real_world_commands(self, command: str, args: list, kwargs: dict, options: dict):
        """Test assembly of real-world command patterns."""
        cmd = cls.new(command, *args, **kwargs, **options)
        result = cmd.assemble()
        # Verify basic structure
        assert result.startswith(command)
        for arg in args:
            assert f'"{arg}"' in result or arg in result

    def test_model_serialization(self):
        """Test that Command can be serialized/deserialized as a Pydantic model."""
        cmd = cls.new('ls', '/tmp', l=True)
        # Serialize to dict
        data = cmd.model_dump()
        assert data['command'] == 'ls'
        assert data['args'] == ['/tmp']
        assert data['kwargs'] == {'l': True}

        # Deserialize from dict
        cmd2 = cls.model_validate(data)
        assert cmd2.assemble() == cmd.assemble()
