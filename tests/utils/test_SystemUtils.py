############
### HEAD ###
############
### STANDARD
from datetime import datetime, timedelta, timezone, UTC
from pathlib import Path
from typing import Any
import hashlib
import importlib
import json
import logging
import time
import pickle
from unittest.mock import MagicMock

### EXTERNAL
import pytest as pyt
import pydantic as pyd

### INTERNAL
from my.infra.constants import NOWHERE
from my.utils import SystemUtils

cls = SystemUtils

#: The SystemUtils *module* (not the class) -- `my.utils` is the Utils facade class by design
#: (see that package's docstring), so dotted-string patching can't reach module globals.
_sysutils_mod = importlib.import_module('my.utils.SystemUtils')


def keep_offset(value: object) -> str:
    """A `Typist.serialize(cases=...)` handler that writes a datetime with its offset intact."""
    assert isinstance(value, datetime)
    return value.isoformat()


############
### DATA ###
############
#: Values spanning what the fleet's hand-rolled JSON helpers see: nesting, key order, text outside
#: ASCII, floats, empty containers, and `None`.
CANONICAL_INPUTS: dict[str, object] = {
    'nested': {'z': [1, {'b': 2, 'a': [3, None]}], 'a': {'y': True, 'x': False}},
    'non-ascii': {'name': 'é', 'cjk': '日本語', 'astral': '\U0001f600'},
    'floats': [0.5196, 1.0, 1e22, -0.0, 123456789.125, 2.5e-7],
    'empty-dict': {},
    'empty-list': [],
    'none': None,
    'key-order': {'b': 1, 'a': 2, 'B': 3, '': 4, '10': 5, '9': 6},
    'scalar': 'text',
}


class _ExampleModel(pyd.BaseModel):
    """A simple pydantic model for testing _multiprint_data."""

    name: str = 'test'
    count: int = 0


############
### BODY ###
############
class TestSystemUtils:
    """Test suite for SystemUtils."""

    # ---------------
    # `0` DATE & TIME
    # ---------------
    def test_posix_none(self):
        result = cls.posix(None)
        assert isinstance(result, datetime)
        assert result.tzinfo == UTC

    @pyt.mark.parametrize(
        'value, expected',
        [
            (
                datetime(2024, 1, 1, 12, tzinfo=UTC),
                datetime(2024, 1, 1, 12, tzinfo=UTC),
            ),
            (
                datetime(2024, 1, 1, 12),
                datetime(2024, 1, 1, 12, tzinfo=UTC),
            ),
            (
                datetime(2024, 1, 1, 12, tzinfo=timezone(-timedelta(hours=5))),
                datetime(2024, 1, 1, 17, tzinfo=UTC),
            ),
        ],
    )
    def test_posix_datetime(self, patch, value: datetime, expected: datetime):
        """Test UTC normalization independently of the host's local timezone."""
        try:
            with patch.context() as local_patch:
                local_patch.setenv('TZ', 'America/New_York')
                time.tzset()
                assert cls.posix(value) == expected
        finally:
            time.tzset()

    def test_posix_timestamp(self):
        timestamp = 1704110400  # 2024-01-01 12:00:00 UTC
        result = cls.posix(timestamp)
        assert isinstance(result, datetime)
        assert result.tzinfo == UTC

    @pyt.mark.parametrize(
        'val, kwargs, expected',
        [
            # Timestamps: the offset is `+00:00`, or `Z` on request
            (0, {}, '1970-01-01T00:00:00+00:00'),
            (0, dict(z=True), '1970-01-01T00:00:00Z'),
            (1704110400, {}, '2024-01-01T12:00:00+00:00'),
            (1704110400, dict(z=True), '2024-01-01T12:00:00Z'),
            # Precision: `auto` writes microseconds only when they are not zero
            (1.5, {}, '1970-01-01T00:00:01.500000+00:00'),
            (1.5, dict(timespec='seconds'), '1970-01-01T00:00:01+00:00'),
            (1.5, dict(timespec='milliseconds'), '1970-01-01T00:00:01.500+00:00'),
            (1.5, dict(z=True, timespec='milliseconds'), '1970-01-01T00:00:01.500Z'),
            (0, dict(z=True, timespec='milliseconds'), '1970-01-01T00:00:00.000Z'),
            (0, dict(z=True, timespec='minutes'), '1970-01-01T00:00Z'),
            # Datetimes: naive is UTC, an offset is converted
            (datetime(2024, 1, 1, 12), {}, '2024-01-01T12:00:00+00:00'),
            (
                datetime(2024, 1, 1, 12, 0, 0, 123456, tzinfo=UTC),
                dict(z=True),
                '2024-01-01T12:00:00.123456Z',
            ),
            (
                datetime(2024, 1, 1, 12, tzinfo=timezone(-timedelta(hours=5))),
                {},
                '2024-01-01T17:00:00+00:00',
            ),
            (
                datetime(2024, 1, 1, 12, tzinfo=timezone(-timedelta(hours=5))),
                dict(z=True),
                '2024-01-01T17:00:00Z',
            ),
        ],
    )
    def test_posix_iso(self, val: int | float | datetime, kwargs: dict[str, Any], expected: str):
        """Test the UTC text of timestamps and datetimes, with the `Z` and precision options."""
        assert cls.posix_iso(val, **kwargs) == expected

    @pyt.mark.parametrize(
        'kwargs, expected',
        [
            ({}, '2024-01-02T03:04:05.678901+00:00'),
            (dict(z=True), '2024-01-02T03:04:05.678901Z'),
            (dict(z=True, timespec='seconds'), '2024-01-02T03:04:05Z'),
        ],
    )
    def test_posix_iso__now(self, patch, kwargs: dict[str, Any], expected: str):
        """Test a missing value formats the clock read through `posix()`."""
        now = datetime(2024, 1, 2, 3, 4, 5, 678901, tzinfo=UTC)
        patch.setattr(cls, 'posix', lambda raw=None: now if raw is None else raw)
        assert cls.posix_iso(**kwargs) == expected

    @pyt.mark.parametrize(
        'kwargs, helper',
        [
            # The hand-written forms of `~/my/ai`, for the aware-UTC datetimes they take
            ({}, lambda m: m.isoformat()),
            (
                dict(z=True, timespec='milliseconds'),
                lambda m: (
                    m.astimezone(UTC).isoformat(timespec='milliseconds').replace('+00:00', 'Z')
                ),
            ),
            (dict(z=True, timespec='seconds'), lambda m: m.strftime('%Y-%m-%dT%H:%M:%SZ')),
        ],
    )
    @pyt.mark.parametrize(
        'moment',
        [
            datetime(2024, 1, 1, tzinfo=UTC),
            datetime(2024, 12, 31, 23, 59, 59, tzinfo=UTC),
            datetime(2024, 5, 6, 7, 8, 9, 123456, tzinfo=UTC),
        ],
    )
    def test_posix_iso__matches_helpers(
        self, moment: datetime, kwargs: dict[str, Any], helper: Any
    ):
        """Test each option set writes the same text as the call it replaces."""
        assert cls.posix_iso(moment, **kwargs) == helper(moment)

    @pyt.mark.parametrize(
        'value, expected',
        [
            (None, timedelta(0)),
            (0, datetime(2024, 1, 2, tzinfo=UTC) - datetime.fromtimestamp(0, UTC)),
            (1704067200, timedelta(days=1)),
            (datetime(2024, 1, 1, tzinfo=UTC), timedelta(days=1)),
        ],
    )
    def test_posix_since(
        self,
        patch,
        value: int | datetime | None,
        expected: timedelta,
    ):
        """Test missing, epoch, timestamp, and datetime elapsed-time inputs."""
        now = datetime(2024, 1, 2, tzinfo=UTC)
        original_posix = cls.posix

        def fixed_posix(raw: int | datetime | None = None) -> datetime:
            return now if raw is None else original_posix(raw)

        patch.setattr(cls, 'posix', fixed_posix)
        assert cls.posix_since(value) == expected

    @pyt.mark.parametrize(
        'val, expected',
        [
            (0.25, 250),  # small values are treated as seconds
            (5, 5000),
            (9.999, 9999),
            (100, 100),  # values >= 10 are already milliseconds
            (timedelta(seconds=2), 2000),
            (timedelta(milliseconds=250), 250),
        ],
    )
    def test_milliseconds(self, val: Any, expected: int):
        assert cls.milliseconds(val) == expected

    def test_milliseconds__datetime_is_epoch_ms(self):
        dt = datetime(1970, 1, 2, tzinfo=UTC)
        assert cls.milliseconds(dt) == 24 * 3600 * 1000

    def test_milliseconds__none_is_now(self):
        assert cls.milliseconds() >= 1_500_000_000_000

    # --------------
    # `1` FILESYSTEM
    # --------------
    def test_validate_dir(self, tmp_path):
        # Valid directory
        assert cls.validate_dir(tmp_path) is True

        # Invalid directory
        with pyt.raises(AssertionError, match='Invalid directory'):
            cls.validate_dir(tmp_path / 'nonexistent')

    def test_validate_file(self, tmp_path):
        # Create a temporary file
        test_file = tmp_path / 'test.txt'
        test_file.write_text('test')

        # Valid file
        assert cls.validate_file(test_file) is True

        # Invalid file
        with pyt.raises(AssertionError, match='Invalid file'):
            cls.validate_file(tmp_path / 'nonexistent.txt')

    @pyt.mark.parametrize(
        'path, old, new, expected',
        [
            (
                Path('/home/user/project/file.py'),
                'project',
                'myproject',
                Path('/home/user/myproject/file.py'),
            ),
            (Path('/a/b/c/d'), 'b', 'x', Path('/a/x/c/d')),
            (Path('/a/b/c'), 'd', 'x', Path('/a/b/c')),  # old not in path
            (Path('relative/path/file'), 'path', 'newpath', Path('relative/newpath/file')),
        ],
    )
    def test_path_sub(self, path: Path, old: str, new: str, expected: Path):
        assert cls.path_sub(path, old, new) == expected

    # ------------
    # `2` TERMINAL
    # ------------
    def test_get_terminal_width(self):
        width = cls.get_terminal_width()
        assert isinstance(width, int)
        assert width > 0

    def test_auto_confirm(self):
        original = cls.AUTO_CONFIRM
        try:
            cls.auto_confirm()
            assert cls.AUTO_CONFIRM is True
        finally:
            cls.AUTO_CONFIRM = original

    @pyt.mark.parametrize(
        'text, color, bold, italic, underline, contains',
        [
            ('Hello', 'red', False, False, False, '%F{red}Hello%f'),
            ('Bold', 'blue', True, False, False, '\033[1m'),  # ANSI code for bold
            ('Italic', 'green', False, True, False, '\033[3m'),  # ANSI code for italic
            ('Underline', 'yellow', False, False, True, '\033[4m'),  # ANSI code for underline
            ('', 'red', False, False, False, ''),  # Empty text
            ('Text', '', False, False, False, 'Text'),  # Empty color
        ],
    )
    def test_zsh_colorize(
        self, text: str, color: str, bold: bool, italic: bool, underline: bool, contains: str
    ):
        result = cls.zsh_colorize(text, color, bold, italic, underline)
        if contains:
            assert contains in result
        else:
            assert result == text or result == ''

    @pyt.mark.parametrize(
        'text, indent',
        [
            ('This is a test sentence that should be wrapped to the terminal width.', 0),
            ('This is a test sentence that should be wrapped with an indent.', 10),
        ],
    )
    def test_terminal_linewrap(self, text: str, indent: int):
        """Test terminal_linewrap with and without reserved indentation."""
        result = cls.terminal_linewrap(text, indent=indent)
        assert isinstance(result, str)
        assert len(result) > 0

    def test_osc11_sequence(self):
        """Build the exact OSC 11 escape sequence: `\\x1b]11;` + color + BEL."""
        assert cls.osc11_sequence('#212225') == '\x1b]11;#212225\x07'

    @pyt.mark.parametrize(
        'method,args,seq',
        [
            ('emit_osc11', ('#212225',), '\x1b]11;#212225\x07'),
            ('set_tab_title', ('corpus:main',), '\x1b]0;corpus:main\x07'),
        ],
    )
    def test_emit_osc__tty(self, patch, method: str, args: tuple, seq: str):
        """A writable /dev/tty receives the sequence and reports True."""
        fake_path = MagicMock()
        patch.setattr(_sysutils_mod, 'Path', fake_path)

        assert getattr(cls, method)(*args) is True

        fake_path.assert_called_once_with('/dev/tty')
        tty = fake_path.return_value.open.return_value.__enter__.return_value
        tty.write.assert_called_once_with(seq)

    @pyt.mark.parametrize(
        'stdout_fallback,expected_out',
        [
            (True, '\x1b]11;#212225\x07'),
            (False, ''),
        ],
    )
    def test_emit_osc11__no_tty(self, patch, capsys, stdout_fallback: bool, expected_out: str):
        """An unopenable /dev/tty falls back to stdout only when permitted, reporting False."""
        fake_path = MagicMock()
        fake_path.return_value.open.side_effect = OSError('no tty')
        patch.setattr(_sysutils_mod, 'Path', fake_path)

        assert cls.emit_osc11('#212225', stdout_fallback=stdout_fallback) is False
        assert capsys.readouterr().out == expected_out

    @pyt.mark.parametrize('stdout_fallback', [True, False])
    def test_set_tab_title__no_tty(self, patch, capsys, stdout_fallback: bool):
        """set_tab_title honors the same stdout-fallback contract as emit_osc11."""
        fake_path = MagicMock()
        fake_path.return_value.open.side_effect = OSError('no tty')
        patch.setattr(_sysutils_mod, 'Path', fake_path)

        assert cls.set_tab_title('corpus:main', stdout_fallback=stdout_fallback) is False
        expected = '\x1b]0;corpus:main\x07' if stdout_fallback else ''
        assert capsys.readouterr().out == expected

    def test_print_in_color(self, patch, capsys):
        """Test print_in_color with a mocked subprocess."""
        mock_result = MagicMock()
        mock_result.stdout = 'colored text\n'
        patch.setattr('subprocess.run', lambda *a, **kw: mock_result)
        cls.print_in_color('test text')
        captured = capsys.readouterr()
        assert 'colored text' in captured.out

    def test_print_in_color__no_shell_injection(self, patch, capsys):
        """Pass command substitutions to zsh as inert argv data, never shell source."""
        text = '$(touch should-not-run)'
        mock_result = MagicMock(stdout=f'{text}\n')
        mock_run = MagicMock(return_value=mock_result)
        patch.setattr('subprocess.run', mock_run)

        cls.print_in_color(text)

        mock_run.assert_called_once_with(
            ['zsh', '-c', 'print -P -- "$1"', 'zsh', text],
            capture_output=True,
            text=True,
            shell=False,
        )
        assert capsys.readouterr().out == f'{text}\n'

    def test_print_in_color__color_output_unchanged(self, patch, capsys):
        """Print zsh's rendered ANSI output unchanged after argv-based execution."""
        mock_result = MagicMock(stdout='\x1b[31mHello\x1b[39m\n')
        patch.setattr('subprocess.run', MagicMock(return_value=mock_result))

        colored = cls.zsh_colorize('Hello', 'red')
        assert colored == '%F{red}Hello%f'
        cls.print_in_color(colored)

        assert capsys.readouterr().out == '\x1b[31mHello\x1b[39m\n'

    # --------------------
    # `.` Confirm & Module
    # --------------------
    def test_confirm__auto_confirm(self):
        """Test that confirm returns True when AUTO_CONFIRM is enabled."""
        original = cls.AUTO_CONFIRM
        try:
            cls.AUTO_CONFIRM = True
            assert cls.confirm('Proceed?') is True
        finally:
            cls.AUTO_CONFIRM = original

    @pyt.mark.parametrize(
        'answer, default_no, expected',
        [
            ('y', False, True),
            ('n', False, False),
            ('y', True, True),
            ('n', True, False),
            ('', True, False),
            ('', False, True),
        ],
    )
    def test_confirm(self, patch, answer: str, default_no: bool, expected: bool):
        """Test explicit answers and empty-input defaults."""
        patch.setattr('builtins.input', lambda *a: answer)
        assert cls.confirm('Proceed?', default_no=default_no) is expected

    @pyt.mark.parametrize(
        'modules, expected',
        [
            (['os', 'sys'], True),
            (['json'], True),
            (['nonexistent_module_xyz'], False),
            (['os', 'nonexistent_module_xyz'], False),
        ],
    )
    def test_is_installed(self, modules: list[str], expected: bool):
        """Test is_installed with real and non-existent modules."""
        assert cls.is_installed(*modules) is expected

    def test_mock_if_uninstalled__installed(self):
        """Test mock_if_uninstalled returns True when deps are installed."""
        result = cls.mock_if_uninstalled('my.test.target', 'os', 'sys')
        assert result is True

    def test_mock_if_uninstalled__not_installed(self, patch):
        """Test mock_if_uninstalled mocks target when deps are missing."""
        import sys

        target = 'my.test.mock_target_xyz'
        # Clean up any prior entry
        sys.modules.pop(target, None)
        try:
            result = cls.mock_if_uninstalled(target, 'nonexistent_dep_xyz')
            assert result is False
            assert target in sys.modules
            assert isinstance(sys.modules[target], MagicMock)
        finally:
            sys.modules.pop(target, None)

    # ----------------------
    # `+` Multiprint & Debug
    # ----------------------
    @pyt.mark.parametrize(
        'data, expected',
        [
            (None, []),
            ('short string', ['short string']),
            ([1, 2], ['[1, 2]']),
            ({'a': 1}, ["{'a': 1}"]),
            (42, ['42']),
            (int, ['int']),
            ('a' * 100, ['...']),
            (list(range(20)), [f'- {i}' for i in range(20)]),
            (
                {f'key_{i}': f'val_{i}' for i in range(10)},
                [f'key_{i}: val_{i}' for i in range(10)],
            ),
            (_ExampleModel(name='hello', count=5), ["{'name': 'hello', 'count': 5}"]),
        ],
    )
    def test_multiprint_data(self, data: object, expected: list[str]):
        """Test concise, shortened, recursive, and model data formatting."""
        assert list(cls._multiprint_data(data)) == expected

    @pyt.mark.parametrize(
        'items, kwargs, expected',
        [
            (('hello', 'world'), {}, 'hello\nworld\n'),
            (('content',), {'title': 'My Title'}, 'My Title\n    content\n'),
            (('hello',), {'indent': 4}, '    hello\n'),
            ((), {'data': {'key': 'value'}}, "{'key': 'value'}\n"),
            ((), {'lines': ['extra1', 'extra2']}, 'extra1\nextra2\n'),
            (('hello',), {'margins': (2, 3)}, '\n\nhello\n\n\n'),
        ],
    )
    def test_multiprint(
        self,
        items: tuple[object, ...],
        kwargs: dict[str, Any],
        expected: str,
    ):
        """Test item, title, indentation, data, line, and margin formatting."""
        assert cls.multiprint(*items, quiet=True, **kwargs) == expected

    @pyt.mark.parametrize(
        'quiet, expected_stdout',
        [
            (True, ''),
            (False, 'hello\n\n'),
        ],
    )
    def test_multiprint__printing(self, capsys, quiet: bool, expected_stdout: str):
        """Test quiet and printing output modes."""
        assert cls.multiprint('hello', quiet=quiet) == 'hello\n'
        assert capsys.readouterr().out == expected_stdout

    @pyt.mark.parametrize(
        'content, kwargs, expected',
        [
            (
                'Test',
                {'width': 40},
                '----------------------------------------\n'
                '----------------- Test -----------------\n'
                '----------------------------------------\n',
            ),
            (
                '',
                {'width': 40},
                '----------------------------------------\n'
                '----------------------------------------\n',
            ),
            (
                'Test',
                {'width': 40, 'indent': 4},
                '    ------------------------------------\n'
                '    --------------- Test ---------------\n'
                '    ------------------------------------\n',
            ),
            (
                'Test',
                {'mark': '=', 'width': 40},
                '========================================\n'
                '================= Test =================\n'
                '========================================\n',
            ),
        ],
    )
    def test_debug_fence(
        self,
        capsys,
        content: str,
        kwargs: dict[str, Any],
        expected: str,
    ):
        """Test content, empty, indented, and custom-mark fences."""
        with cls.debug_fence(content, **kwargs):
            pass
        assert capsys.readouterr().out == expected

    # ------------------
    # `*` Path & Logging
    # ------------------
    @pyt.mark.parametrize(
        'raw, expected',
        [
            ('', NOWHERE),
            (None, NOWHERE),
            ('$NONEXISTENT_VAR_XYZ', NOWHERE),
            ('/tmp', Path('/tmp')),
        ],
    )
    def test_path(self, raw: str | None, expected: Path):
        """Test sentinel-producing and absolute path resolution."""
        cls._path.cache_clear()
        assert cls.path(raw) == expected

    def test_path__nowhere_is_non_traversable(self):
        """NOWHERE must not silently become a readable, walkable directory."""
        nowhere = cls.path(None)
        assert isinstance(nowhere, Path)
        assert nowhere is NOWHERE
        assert not nowhere.exists()
        assert not nowhere.is_dir()
        assert not nowhere.is_file()
        assert list(nowhere.iterdir()) == []
        assert list(nowhere.glob('*')) == []
        assert list(nowhere.rglob('*')) == []
        with pyt.raises(FileNotFoundError):
            nowhere.mkdir()
        with pyt.raises(FileNotFoundError):
            nowhere.read_text()

    def test_log__materializes_message(self, caplog):
        """Test that loose arguments become a real message instead of a live map."""
        with caplog.at_level(logging.DEBUG):
            cls.log('hello', 'world', _level=logging.INFO)
        assert caplog.records[-1].getMessage() == 'hello world'

    @pyt.mark.parametrize(
        'method, level',
        [
            ('info', logging.INFO),
            ('error', logging.ERROR),
            ('warn', logging.WARNING),
        ],
    )
    def test_log_methods(self, caplog, method: str, level: int):
        """Test convenience loggers without an explicit kwargs argument."""
        with caplog.at_level(logging.DEBUG):
            getattr(cls, method)('message')
        assert caplog.records[-1].levelno == level
        assert caplog.records[-1].getMessage() == 'message'

    # -------------
    # `*2` File I/O
    # -------------
    @pyt.mark.parametrize(
        'file, message',
        [
            ('', 'No file provided'),
            ('/tmp/nonexistent_file_xyz.json', 'No/Invalid file'),
        ],
    )
    def test_from_file__invalid(self, file: str, message: str):
        """Test empty and nonexistent file rejection."""
        with pyt.raises(ValueError, match=message):
            cls.from_file(file)

    @pyt.mark.parametrize(
        'suffix, content',
        [
            ('.json', '{"key": "value"}'),
            ('.yaml', 'key: value\n'),
            ('.toml', 'key = "value"\n'),
            ('.pkl', pickle.dumps({'key': 'value'})),
        ],
    )
    def test_from_file(self, tmp_path, suffix: str, content: str | bytes):
        """Test loading every supported file format."""
        file = tmp_path / f'test{suffix}'
        if isinstance(content, bytes):
            file.write_bytes(content)
        else:
            file.write_text(content)
        cls._path.cache_clear()
        assert cls.from_file(file) == {'key': 'value'}

    def test_from_file__unsupported_type(self, tmp_path):
        """Test from_file raises ValueError for unsupported file type."""
        cls._path.cache_clear()
        file = tmp_path / 'test.txt'
        file.write_text('hello')
        with pyt.raises(ValueError, match='Unsupported file type'):
            cls.from_file(file)

    def test_to_file__empty(self):
        """Test to_file does nothing when file is empty."""
        cls.to_file({'key': 'value'}, '')

    @pyt.mark.parametrize(
        'suffix, as_string',
        [
            ('.json', False),
            ('.yaml', False),
            ('.toml', False),
            ('.pkl', False),
            ('.json', True),
        ],
    )
    def test_to_file(self, tmp_path, suffix: str, as_string: bool):
        """Test every supported format and both accepted path forms."""
        file = tmp_path / f'test{suffix}'
        destination = str(file) if as_string else file
        cls.to_file({'key': 'value'}, destination)
        assert file.exists()
        cls._path.cache_clear()
        assert cls.from_file(file) == {'key': 'value'}

    def test_to_file__unsupported(self, tmp_path, caplog):
        """Test to_file logs error for unsupported file type."""
        file = tmp_path / 'test.txt'
        with caplog.at_level(logging.ERROR):
            cls.to_file({'key': 'value'}, file)
        assert any('Unsupported' in r.getMessage() for r in caplog.records)

    # ---------------
    # `*2` from_json
    # ---------------
    @pyt.mark.parametrize(
        'content, as_file, tvar, cast, expected',
        [
            (None, False, dict, True, {}),
            ('', False, dict, True, {}),
            ('{"key": "value"}', False, dict, True, {'key': 'value'}),
            ('{"key": "value"}', True, dict, True, {'key': 'value'}),
            ('{"a": 1}', False, list, True, ['a']),
        ],
    )
    def test_from_json(
        self,
        tmp_path,
        content: str | None,
        as_file: bool,
        tvar: type[Any],
        cast: bool,
        expected: object,
    ):
        """Test empty, text, file, and casted JSON inputs."""
        source: str | Path | None = content
        if as_file:
            source = tmp_path / 'test.json'
            source.write_text(content or '')
        assert cls.from_json(source, tvar, cast=cast) == expected

    @pyt.mark.parametrize(
        'content, tvar, cast, error, message',
        [
            ('{"a": 1}', list, False, TypeError, 'Expected'),
            (object(), dict, True, ValueError, 'Unsupported input type'),
            # A lone minus sign is not a document, though the fast decoder reads it as `0`
            ('-', dict, True, ValueError, 'Expected object or value'),
            # Text that is cut short fails in both decoding modes
            ('{"a": ', dict, True, ValueError, 'Expected object or value'),
        ],
    )
    def test_from_json__invalid(
        self,
        content: object,
        tvar: type[Any],
        cast: bool,
        error: type[Exception],
        message: str,
    ):
        """Test type mismatches and unsupported runtime inputs."""
        with pyt.raises(error, match=message):
            cls.from_json(content, tvar, cast=cast)  # pyrefly: ignore[bad-argument-type]

    @pyt.mark.parametrize(
        'text, as_file',
        [
            # Decimals that the fast decoder rounds up by one unit in the last place
            ('{"mean": 0.5196}', False),
            ('{"mean": 0.5196}', True),
            ('[0.6, 0.2246, 0.7646, 0.1]', False),
            ('[0.6, 0.2246, 0.7646, 0.1]', True),
            # The edges of the double range
            ('[1.7976931348623157e308, 2.2250738585072014e-308]', False),
            ('[-0.0, 1e22, 123456789.123456789, 1E5]', False),
            # Integers stay integers
            ('[0, -7, 9007199254740993]', False),
        ],
    )
    def test_from_json__floats_match_stdlib(self, tmp_path, text: str, as_file: bool):
        """Test every number decodes to what `json.loads` returns, for text and for files."""
        expected = json.loads(text)
        source: str | Path = text
        if as_file:
            source = tmp_path / 'floats.json'
            source.write_text(text)
        result = cls.from_json(source, type(expected))
        # Re-serializing compares the digits and the int/float split, which `==` forgives
        assert json.dumps(result) == json.dumps(expected)

    @pyt.mark.parametrize(
        'text, expected',
        [
            # Past the double range: the precise decoder refuses, the default mode answers
            ('[1e400]', [float('inf')]),
            ('[-1e400]', [float('-inf')]),
            # Below the normal range the default mode answers zero, as it did before
            ('[5e-324]', [0.0]),
        ],
    )
    def test_from_json__range_fallback(self, text: str, expected: list):
        """Test that inputs which loaded before the precise decoder still load."""
        assert cls.from_json(text, list) == expected

    # ---------------
    # `*2` is_pathy
    # ---------------
    @pyt.mark.parametrize(
        'text, expected',
        [
            ('/home/user/file.txt', True),
            ('~/Documents', True),
            ('../parent/dir', True),
            ('C:\\Users\\test', True),
            ('hello', False),
            ('abc', False),
            ('a' * 300, False),
        ],
    )
    def test_is_pathy(self, text: str, expected: bool):
        """Test is_pathy heuristic for path-like strings."""
        assert cls.is_pathy(text) is expected

    # ---------------
    # `*2` from_yaml
    # ---------------
    @pyt.mark.parametrize(
        'content, as_file, expected',
        [
            (None, False, {}),
            ('', False, {}),
            ('key: value\n', False, {'key': 'value'}),
            (b'key: value\n', False, {'key': 'value'}),
            ('key: value\n', True, {'key': 'value'}),
            ('null', False, {}),
            ('```yaml\nkey: value\n```', False, {'key': 'value'}),
            ('```yml\nkey: value\n```', False, {'key': 'value'}),
            ('  ``` YAML  \nkey: value\n```  \n', False, {'key': 'value'}),
            ('\t```  YmL\t\r\nkey: value\r\n```\t', False, {'key': 'value'}),
            (b'```YAML\nkey: value\n```', False, {'key': 'value'}),
            ('```yaml\n```', False, {}),
        ],
    )
    def test_from_yaml(
        self,
        tmp_path,
        content: str | bytes | None,
        as_file: bool,
        expected: object,
    ):
        """Test empty, text, bytes, file, and null YAML inputs."""
        source: str | bytes | Path | None = content
        if as_file:
            source = tmp_path / 'test.yaml'
            if isinstance(content, bytes):
                source.write_bytes(content)
            else:
                source.write_text(content or '')
        assert cls.from_yaml(source) == expected

    @pyt.mark.parametrize(
        'content, tvar, cast, error, message',
        [
            ('key: value', list, False, TypeError, 'Expected'),
            ('hello', int, True, TypeError, 'Expected'),
            ('```yaml\nkey: value', dict, True, ValueError, 'Invalid YAML fence'),
            ('```json\n{"key": "value"}\n```', dict, True, ValueError, 'Invalid YAML fence'),
            ('```yaml key: value```', dict, True, ValueError, 'Invalid YAML fence'),
            ('```yaml\nkey: value\n````', dict, True, ValueError, 'Invalid YAML fence'),
        ],
    )
    def test_from_yaml__invalid(
        self,
        content: str,
        tvar: type[Any],
        cast: bool,
        error: type[Exception],
        message: str,
    ):
        """Test type mismatches and malformed fenced YAML."""
        with pyt.raises(error, match=message):
            cls.from_yaml(content, tvar, cast=cast)

    @pyt.mark.parametrize(
        'content, as_file, yaml_version, expected',
        [
            # Plain scalars with a leading zero: an integer in 1.2, a string in 1.1 unless octal
            ('id: 0892667311', False, '1.2', {'id': 892667311}),
            ('id: 0892667311', False, '1.1', {'id': '0892667311'}),
            ('id: 0892667311', True, '1.1', {'id': '0892667311'}),
            ('ddc: 080', False, '1.2', {'ddc': 80}),
            ('ddc: 080', False, '1.1', {'ddc': '080'}),
            ('ddc: 0123', False, '1.1', {'ddc': 83}),
            ('ddc: 0123', False, '1.2', {'ddc': 123}),
            # Quoted scalars are text in both specifications
            ("id: '0892667311'", False, '1.2', {'id': '0892667311'}),
            ("id: '0892667311'", False, '1.1', {'id': '0892667311'}),
            # Words 1.1 reads as booleans
            ('on: yes', False, '1.2', {'on': 'yes'}),
            ('on: yes', False, '1.1', {True: True}),
            ('flags: [no, off]', False, '1.1', {'flags': [False, False]}),
            ('flags: [no, off]', False, '1.2', {'flags': ['no', 'off']}),
            # What the two agree on
            ('a: 1\nb: [x, 2.5]\nc: true', False, '1.1', {'a': 1, 'b': ['x', 2.5], 'c': True}),
            ('a: 1\nb: [x, 2.5]\nc: true', False, '1.2', {'a': 1, 'b': ['x', 2.5], 'c': True}),
            ('', False, '1.1', {}),
            ('```yaml\nid: 080\n```', False, '1.1', {'id': '080'}),
            (b'id: 080', False, '1.1', {'id': '080'}),
        ],
    )
    def test_from_yaml__version(
        self,
        tmp_path,
        content: str | bytes,
        as_file: bool,
        yaml_version: Any,
        expected: object,
    ):
        """Test that `yaml_version` picks how plain scalars resolve, for text and for files."""
        source: str | bytes | Path = content
        if as_file:
            source = tmp_path / 'version.yaml'
            source.write_text(content if isinstance(content, str) else content.decode())
        assert cls.from_yaml(source, yaml_version=yaml_version) == expected

    @pyt.mark.parametrize(
        'content, yaml_version, error, message',
        [
            ('a: 1', '2', ValueError, 'Unsupported YAML version'),
            ('a: 1', '1.0', ValueError, 'Unsupported YAML version'),
            ('a: [1', '1.1', ValueError, 'Invalid YAML'),
        ],
    )
    def test_from_yaml__version_invalid(
        self, content: str, yaml_version: Any, error: type[Exception], message: str
    ):
        """Test an unknown version and malformed 1.1 text both raise ValueError."""
        with pyt.raises(error, match=message):
            cls.from_yaml(content, yaml_version=yaml_version)

    # ---------------
    # `*2` from_toml
    # ---------------
    @pyt.mark.parametrize(
        'content, tvar, expected',
        [
            (None, dict, {}),
            ('', dict, {}),
            ('key = "value"\n', dict, {'key': 'value'}),
            (b'key = "value"\n', dict, {'key': 'value'}),
            ('key = "value"', list, ['key']),
        ],
    )
    def test_from_toml(self, content: str | bytes | None, tvar: type[Any], expected: object):
        """Test empty, text, bytes, and casted TOML inputs."""
        assert cls.from_toml(content, tvar, cast=True) == expected

    def test_from_toml__invalid(self):
        """Test rejecting a type mismatch when casting is disabled."""
        with pyt.raises(TypeError, match='Expected'):
            cls.from_toml('key = "value"', list, cast=False)

    # ---------------
    # `*2` from_pickle
    # ---------------
    @pyt.mark.parametrize(
        'data, tvar, expected',
        [
            (None, dict, {}),
            (pickle.dumps({'key': 'value'}), dict, {'key': 'value'}),
            (
                pickle.dumps({'key': 'value'}, protocol=0).decode('ascii'),
                dict,
                {'key': 'value'},
            ),
            (pickle.dumps({'a': 1}), list, ['a']),
        ],
    )
    def test_from_pickle(
        self,
        data: str | bytes | None,
        tvar: type[Any],
        expected: object,
    ):
        """Test empty, binary, protocol-zero text, and casted pickle inputs."""
        assert cls.from_pickle(data, tvar, cast=True) == expected

    def test_from_pickle__invalid(self):
        """Test rejecting a type mismatch when casting is disabled."""
        with pyt.raises(TypeError, match='Expected'):
            cls.from_pickle(pickle.dumps({'a': 1}), list, cast=False)

    # ------------------
    # `*2` Serialization
    # ------------------
    @pyt.mark.parametrize(
        'method, language',
        [
            ('to_yaml', 'yaml'),
            ('to_json', 'json'),
            ('to_toml', 'toml'),
        ],
    )
    def test_serializers__wrap(self, method: str, language: str):
        """Test markdown fencing for every text serializer."""
        result = getattr(cls, method)({'key': 'value'}, wrap=True)
        assert result.startswith(f'```{language}\n')
        assert result.endswith('```')

    @pyt.mark.parametrize(
        'data, expected',
        [
            ({'key': 'value'}, ('key', 'value')),
            ([1, 2, 3], ('content',)),
        ],
    )
    def test_to_toml(self, data: object, expected: tuple[str, ...]):
        """Test mapping serialization and non-mapping content wrapping."""
        result = cls.to_toml(data)
        assert all(fragment in result for fragment in expected)

    def test_to_pickle(self):
        """Test to_pickle returns valid pickle bytes."""
        data = {'key': 'value'}
        result = cls.to_pickle(data)
        assert isinstance(result, bytes)
        assert pickle.loads(result) == data

    def test_serialize(self):
        """Test serialize is a thin wrapper around ty.serialize."""
        result = cls.serialize({'key': 'value'})
        assert result == {'key': 'value'}

    def test_serialize__aware_datetime_is_utc_and_cases_keep_offsets(self):
        """`to_json` writes UTC wall time; serializing with `cases=` first keeps the offset."""
        when = datetime(2026, 10, 20, 12, 34, 56, tzinfo=timezone(timedelta(hours=-4)))
        assert json.loads(cls.to_json({'when': when})) == {'when': '2026-10-20T16:34:56'}

        kept = cls.typist().serialize({'when': when}, cases={datetime: keep_offset})
        assert json.loads(cls.to_json(kept)) == {'when': '2026-10-20T12:34:56-04:00'}

    # ------------------------------
    # `*2` Hashing and canonical JSON
    # ------------------------------
    @pyt.mark.parametrize(
        'data, expected',
        [
            # Bytes
            (b'', 'e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855'),
            (b'abc', 'ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad'),
            # Text is its UTF-8 bytes: no stripping, no newline normalization
            ('', 'e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855'),
            ('abc', 'ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad'),
            ('é', '4a99557e4033c3539de2eb65472017cad5f9557f7a0625a09f1c3f6e2ba69c4c'),
            ('日本語 ✓', '82efc577ff540f650c66470f0e788cccfa601d56f1e5350f7078aaa0398f05d3'),
            (' padded ', 'fcbb3c58e90dce60fdf595f69c4ff76f307995fd461219fd7d50383a84571338'),
            ('line\r\n', '893e89e669b5a4f9e5136d565f51e341a0c5e5531816c9c1a806d90df66a45f4'),
            # A `str` is text even when it looks like a path
            ('/tmp/x.txt', '5e044a98f005ffec08335b07fd993288c16bcb9f849d6373a3339fc21863066f'),
        ],
    )
    def test_sha256(self, data: bytes | str, expected: str):
        """Test hex digests of bytes and text against known vectors."""
        assert cls.sha256(data) == expected

    @pyt.mark.parametrize(
        'content',
        [
            b'',
            b'abc',
            'é\n'.encode(),
            # Past the chunk size of any streaming read
            bytes(range(256)) * 20_000,
        ],
    )
    def test_sha256__path(self, tmp_path, content: bytes):
        """Test a `Path` hashes the bytes of the file it names, read in chunks."""
        file = tmp_path / 'blob.bin'
        file.write_bytes(content)
        assert cls.sha256(file) == hashlib.sha256(content).hexdigest()
        assert cls.sha256(file) == cls.sha256(content)

    @pyt.mark.parametrize(
        'data, error',
        [
            (Path('/nonexistent/blob.bin'), FileNotFoundError),
            ('\ud800', UnicodeEncodeError),
        ],
    )
    def test_sha256__invalid(self, data: str | Path, error: type[Exception]):
        """Test a missing file and text that UTF-8 cannot encode both raise."""
        with pyt.raises(error):
            cls.sha256(data)

    @pyt.mark.parametrize(
        'value, kwargs, expected',
        [
            # Compact, sorted at every depth
            ({'b': 1, 'a': 2}, {}, '{"a":2,"b":1}'),
            ({'z': [1, {'b': 2, 'a': [3, None]}]}, {}, '{"z":[1,{"a":[3,null],"b":2}]}'),
            ({'b': 1, 'a': 2, 'B': 3, '10': 4, '9': 5}, {}, '{"10":4,"9":5,"B":3,"a":2,"b":1}'),
            # Scalars, empties, and keys that are not strings
            (None, {}, 'null'),
            ('text', {}, '"text"'),
            ({}, {}, '{}'),
            ([], {}, '[]'),
            ((1, 2), {}, '[1,2]'),
            ({2: 'a', 1: 'b'}, {}, '{"1":"b","2":"a"}'),
            ({None: 'a'}, {}, '{"null":"a"}'),
            # Floats keep Python's shortest round-trip spelling
            ([0.5196, 1.0, 1e22, -0.0, 2.5e-7], {}, '[0.5196,1.0,1e+22,-0.0,2.5e-07]'),
            # Non-ASCII text: escaped by default, written as itself on request
            ({'name': 'é'}, {}, '{"name":"\\u00e9"}'),
            ({'name': 'é'}, dict(ensure_ascii=True), '{"name":"\\u00e9"}'),
            ({'name': 'é'}, dict(ensure_ascii=False), '{"name":"é"}'),
            ({'s': '\U0001f600'}, {}, '{"s":"\\ud83d\\ude00"}'),
            ({'s': '\U0001f600'}, dict(ensure_ascii=False), '{"s":"\U0001f600"}'),
            # A trailing line feed
            ({'a': 1}, dict(newline=True), '{"a":1}\n'),
            (None, dict(newline=True), 'null\n'),
            # Indented form: sorted, one space after the colon, no trailing spaces
            ({'b': [1], 'a': {}}, dict(indent=2), '{\n  "a": {},\n  "b": [\n    1\n  ]\n}'),
            ({'a': [1]}, dict(indent=2, newline=True), '{\n  "a": [\n    1\n  ]\n}\n'),
            ([], dict(indent=2), '[]'),
            ({'a': 1}, dict(indent=4), '{\n    "a": 1\n}'),
            ({'é': 1}, dict(indent=2, ensure_ascii=False, newline=True), '{\n  "é": 1\n}\n'),
        ],
    )
    def test_canonical_json(self, value: object, kwargs: dict[str, Any], expected: str):
        """Test the one form: sorted keys, compact or indented, with the output options."""
        assert cls.canonical_json(value, **kwargs) == expected

    @pyt.mark.parametrize(
        'kwargs, helper',
        [
            # The groups of hand-rolled helpers that the inventory found in `~/my/ai`
            (
                {},
                lambda v: json.dumps(v, sort_keys=True, separators=(',', ':')),
            ),
            (
                dict(ensure_ascii=False),
                lambda v: json.dumps(v, sort_keys=True, separators=(',', ':'), ensure_ascii=False),
            ),
            (
                dict(ensure_ascii=False, newline=True),
                lambda v: (
                    json.dumps(v, sort_keys=True, separators=(',', ':'), ensure_ascii=False) + '\n'
                ),
            ),
            (
                dict(indent=2, newline=True),
                lambda v: json.dumps(v, indent=2, sort_keys=True) + '\n',
            ),
            (
                dict(indent=2, ensure_ascii=False, newline=True),
                lambda v: json.dumps(v, indent=2, sort_keys=True, ensure_ascii=False) + '\n',
            ),
        ],
    )
    @pyt.mark.parametrize('name', list(CANONICAL_INPUTS))
    def test_canonical_json__matches_helpers(self, name: str, kwargs: dict[str, Any], helper: Any):
        """Test each option set writes the same bytes as the `json.dumps()` call it replaces."""
        value = CANONICAL_INPUTS[name]
        assert cls.canonical_json(value, **kwargs) == helper(value)

    @pyt.mark.parametrize('name', list(CANONICAL_INPUTS))
    def test_canonical_json__round_trips(self, name: str):
        """Test the text parses back to the value and is stable under a second pass."""
        text = cls.canonical_json(CANONICAL_INPUTS[name])
        assert json.loads(text) == CANONICAL_INPUTS[name]
        assert cls.canonical_json(json.loads(text)) == text

    @pyt.mark.parametrize(
        'value, error, message',
        [
            (float('nan'), ValueError, 'Out of range float values'),
            ([float('inf')], ValueError, 'Out of range float values'),
            ({'a': float('-inf')}, ValueError, 'Out of range float values'),
            ({1, 2}, TypeError, 'not JSON serializable'),
            ({'when': datetime(2026, 1, 1)}, TypeError, 'not JSON serializable'),
            (b'bytes', TypeError, 'not JSON serializable'),
            ({1: 'a', 'b': 2}, TypeError, "'<' not supported"),
        ],
    )
    def test_canonical_json__invalid(self, value: object, error: type[Exception], message: str):
        """Test values with no canonical text raise instead of being guessed at."""
        with pyt.raises(error, match=message):
            cls.canonical_json(value)

    @pyt.mark.parametrize(
        'value, kwargs, expected',
        [
            # Compact text, sorted at every depth
            ({'a': 1}, {}, '015abd7f5cc57a2dd94b7590f04ad8084273905ee33ec5cebeae62276a97f862'),
            (
                {'b': 1, 'a': 2},
                {},
                'd3626ac30a87e6f7a6428233b3c68299976865fa5508e4267c5415c76af7a772',
            ),
            (
                {'z': [1, {'b': 2, 'a': [3, None]}]},
                {},
                '0b501360411998d177ff3eeed670eeaeabb5067a67ce4643e2978f9df8bcdfe8',
            ),
            (
                [0.5196, 1.0, 1e22, -0.0, 2.5e-7],
                {},
                'f2c00649f5c753b0f687a31dc13a64c3b9079b7f0d05eadf954801fc66404f96',
            ),
            # Scalars and empties
            ({}, {}, '44136fa355b3678a1146ad16f7e8649e94fb4fc21fe77e8310c060f61caaff8a'),
            ([], {}, '4f53cda18c2baa0c0354bb5f9a3ecbe5ed12ab4d8e11ba873c2f11161202b945'),
            (None, {}, '74234e98afe7498fb5daf1f36ac2d78acc339464f950703b8c019892f982b90b'),
            ('text', {}, '1e1d0f251d3a76fa2b1bfc81164078572623403887db02988b504b0492e9f076'),
            # A trailing line feed changes the digest
            (
                {'a': 1},
                dict(newline=True),
                'e346432021b04179518d9614f3560ccd71354a4ee101ddcb893d6959a9d6301c',
            ),
            # Non-ASCII text: escaped or written as itself
            (
                {'name': 'é'},
                {},
                'adad3fb0d32adb4fd93b9b1db248f1abe779f418b732b84c974df0110e8b26ab',
            ),
            (
                {'name': 'é'},
                dict(ensure_ascii=False),
                '2f16b8477146a1b2ba7d6bb7cf7c9979c191cc2838a107dbf5f0d920b4cb3ba1',
            ),
            (
                {'name': 'é'},
                dict(ensure_ascii=False, newline=True),
                '126db238d56f3c6d83c75306fc8e78dc887ddf97e46680aa68d400393fd4e2ec',
            ),
        ],
    )
    def test_sha256_json(self, value: object, kwargs: dict[str, Any], expected: str):
        """Test hex digests of canonical JSON against known vectors."""
        assert cls.sha256_json(value, **kwargs) == expected

    @pyt.mark.parametrize(
        'kwargs, helper',
        [
            # The groups of hand-rolled helpers that the inventory found in `~/my/ai`
            (
                {},
                lambda v: hashlib.sha256(
                    json.dumps(v, sort_keys=True, separators=(',', ':')).encode()
                ).hexdigest(),
            ),
            (
                dict(ensure_ascii=False, newline=True),
                lambda v: hashlib.sha256(
                    (
                        json.dumps(v, ensure_ascii=False, separators=(',', ':'), sort_keys=True)
                        + '\n'
                    ).encode()
                ).hexdigest(),
            ),
        ],
    )
    @pyt.mark.parametrize('name', list(CANONICAL_INPUTS))
    def test_sha256_json__matches_helpers(self, name: str, kwargs: dict[str, Any], helper: Any):
        """Test each option set gives the digest of the `json.dumps()` call it replaces."""
        value = CANONICAL_INPUTS[name]
        assert cls.sha256_json(value, **kwargs) == helper(value)

    @pyt.mark.parametrize('name', list(CANONICAL_INPUTS))
    def test_sha256_json__is_sha256_of_text(self, name: str):
        """Test the digest is `sha256()` of the canonical text, in each option set."""
        value = CANONICAL_INPUTS[name]
        assert cls.sha256_json(value) == cls.sha256(cls.canonical_json(value))
        assert cls.sha256_json(value, ensure_ascii=False, newline=True) == cls.sha256(
            cls.canonical_json(value, ensure_ascii=False, newline=True)
        )

    @pyt.mark.parametrize(
        'value, error',
        [
            (float('nan'), ValueError),
            ({'a': float('inf')}, ValueError),
            ({1, 2}, TypeError),
            (b'bytes', TypeError),
        ],
    )
    def test_sha256_json__invalid(self, value: object, error: type[Exception]):
        """Test values with no canonical text raise instead of being hashed."""
        with pyt.raises(error):
            cls.sha256_json(value)

    # ---------
    # `4` SHELL
    # ---------
    @pyt.fixture
    def resolved_tmp_path(self, tmp_path: Path) -> str:
        """`str(tmp_path.resolve())`, precomputed outside any async test (ASYNC240)."""
        return str(tmp_path.resolve())

    def test_clean_shell_args__flattens_and_splits(self):
        result = list(cls._clean_shell_args(('git status', ['--short', '-b']), {}))
        assert result == ['git', 'status', '--short', '-b']

    def test_clean_shell_args__kwargs_become_flags(self):
        result = list(cls._clean_shell_args(('cmd',), {'v': True, 'depth': '2'}))
        assert result == ['cmd', '-v', '--depth', '2']

    def test_clean_shell_args__iterable_values_repeat_flag(self):
        result = list(cls._clean_shell_args(('cmd',), {'opt': ['a', 'b']}))
        assert result == ['cmd', '--opt', 'a', '--opt', 'b']

    def test_ex__basic_output(self):
        assert cls.ex('echo hello') == 'hello'

    def test_ex__failure_returns_none(self):
        assert cls.ex('false') is None

    def test_ex__cwd_is_applied(self, tmp_path: Path):
        """`cwd=` must change the subprocess working directory, not become a CLI flag."""
        assert cls.ex('pwd', cwd=tmp_path) == str(tmp_path.resolve())

    def test_ex__cwd_not_leaked_into_argv(self, tmp_path: Path):
        """If cwd leaked through kwargs it would surface as a literal `--cwd` argument."""
        out = cls.ex('echo marker', cwd=tmp_path)
        assert out == 'marker'
        assert '--cwd' not in (out or '')

    @pyt.mark.asyncio
    async def test_exa__basic_output(self):
        assert await cls.exa('echo hello') == 'hello'

    @pyt.mark.asyncio
    async def test_exa__failure_returns_none(self):
        assert await cls.exa('false') is None

    @pyt.mark.asyncio
    async def test_exa__cwd_is_applied(self, tmp_path: Path, resolved_tmp_path: str):
        """`cwd=` must change the subprocess working directory, not become a CLI flag."""
        assert await cls.exa('pwd', cwd=tmp_path) == resolved_tmp_path

    @pyt.mark.asyncio
    async def test_exa__cwd_not_leaked_into_argv(self, tmp_path: Path):
        out = await cls.exa('echo marker', cwd=tmp_path)
        assert out == 'marker'
        assert '--cwd' not in (out or '')

    @pyt.mark.asyncio
    async def test_exa__nonexistent_cwd_returns_none(self, tmp_path: Path):
        """An invalid cwd fails the subprocess launch and is swallowed to None."""
        assert await cls.exa('echo hello', cwd=tmp_path / 'missing') is None

    def test_execute__forwards_to_ex_including_cwd(self, tmp_path: Path):
        assert cls.execute('pwd', cwd=tmp_path) == str(tmp_path.resolve())

    @pyt.mark.asyncio
    async def test_execute_async__forwards_to_exa_including_cwd(
        self, tmp_path: Path, resolved_tmp_path: str
    ):
        assert await cls.execute_async('pwd', cwd=tmp_path) == resolved_tmp_path
