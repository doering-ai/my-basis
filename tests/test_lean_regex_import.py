"""The regex entry points stay cheap to import: no numpy, pandas, dateutil or srsly.

`from my.regex import RegexStore` sits on the format path of myForm's sentence splitter, so its
import cost is paid on every run. It once loaded all four heavy modules: numpy through `Buffer`'s
fence table, dateutil through `my.typing`, and srsly (which imports numpy itself) through
`my.caches`. Each probe runs in a fresh interpreter in isolated mode (`-I`), because the in-process
`sys.modules` is already polluted by the rest of the suite.
"""

############
### HEAD ###
############
### STANDARD
import json
import os
import subprocess
import sys

### EXTERNAL
import pytest as pyt

############
### DATA ###
############
#: The third-party modules whose import cost the regex path must never pay.
HEAVY = ('numpy', 'pandas', 'dateutil', 'srsly')

#: The `my` packages whose import chains used to drag `HEAVY` in. Keeping them off the path is what
#: keeps `HEAVY` off it, so a regression names its cause here before it names its victim above.
CHAINS = ('my.typing', 'my.caches')


############
### BODY ###
############
def _loaded_after(statement: str, *, plugins: bool = True) -> set[str]:
    """Run `statement` in a fresh isolated interpreter and return the modules it left imported.

    Args:
        statement: The Python statement to execute.
        plugins: Whether pydantic may discover installed plugins (an installed Logfire plugin
            imports asyncio and OpenTelemetry on the first model definition).
    Returns:
        The names in `sys.modules` after the statement ran.
    """
    env = dict(os.environ)
    if not plugins:
        env['PYDANTIC_DISABLE_PLUGINS'] = '1'
    code = f'{statement}\nimport json, sys\nprint(json.dumps(sorted(sys.modules)))'
    proc = subprocess.run(
        [sys.executable, '-I', '-c', code],
        capture_output=True,
        text=True,
        timeout=120,
        env=env,
    )
    assert proc.returncode == 0, proc.stderr
    return set(json.loads(proc.stdout.strip().splitlines()[-1]))


class TestRegexImportIsLean:
    @pyt.mark.parametrize(
        'statement',
        [
            'from my.regex import RegexStore',
            'from my import RegexStore',
            'from my import Buffer',
            'from my import Span',
            'import my.regex',
        ],
    )
    def test_import__loads_no_heavy_module(self, statement: str):
        loaded = _loaded_after(statement)
        assert not {m for m in HEAVY if m in loaded}, f'`{statement}` imported a heavy module'
        assert not {m for m in CHAINS if m in loaded}, f'`{statement}` imported a heavy chain'

    @pyt.mark.parametrize(
        'statement, absent',
        [
            ('import my.caches', ('numpy', 'srsly')),
            ('import my.typing', ('numpy', 'srsly', 'dateutil')),
            ('from my import ut', ('numpy', 'pandas', 'srsly', 'dateutil', 'my.typing')),
        ],
    )
    def test_leaf_import__defers_its_dependencies(self, statement: str, absent: tuple[str, ...]):
        loaded = _loaded_after(statement)
        assert not {m for m in absent if m in loaded}

    @pyt.mark.parametrize('statement', ['from my import ut', 'from my.regex import RegexStore'])
    def test_import__defers_asyncio_and_unittest(self, statement: str):
        """Neither is needed until an async or mocking call, and they cost about 10 ms together."""
        loaded = _loaded_after(statement, plugins=False)
        assert not {m for m in ('asyncio', 'unittest') if m in loaded}


class TestDeferredImportsStillResolve:
    """Each deferred import must still happen, at the first call that needs it."""

    def test_regex_store__matches_without_typing(self):
        """A match builds a `MatchData`, which must work before `my.typing` has loaded."""
        loaded = _loaded_after(
            'from my.regex import RegexStore\n'
            "store = RegexStore.new(num=r'(?P<n>\\d+)')\n"
            "assert store.match('num', '12').text == '12'"
        )
        assert not {m for m in HEAVY if m in loaded}

    def test_predicate__loads_typing_on_first_coercion(self):
        loaded = _loaded_after(
            'import sys\n'
            'from my.regex import MatchData\n'
            "assert 'my.typing' not in sys.modules\n"
            "assert MatchData.new({'k': ['v1']}, k='v2')['k'] == ['v1', 'v2']\n"
            "assert 'my.typing' in sys.modules"
        )
        assert 'numpy' not in loaded

    def test_span__coerces_strings_through_typing(self):
        loaded = _loaded_after(
            'import sys\n'
            'from my import Span\n'
            "assert 'my.typing' not in sys.modules\n"
            'assert Span._fast(1, 2) == (1, 2)\n'
            "assert 'my.typing' not in sys.modules\n"
            "assert Span('3-5') == (3, 5)\n"
            "assert 'my.typing' in sys.modules"
        )
        assert 'numpy' not in loaded

    def test_fences_array__imports_numpy_on_first_read(self):
        """A buffer tracks fences without numpy; only a reader of the array view pays for it."""
        loaded = _loaded_after(
            'import sys\n'
            'from my import Buffer\n'
            "buf = Buffer.new('a `b` c `d` e', fence_rgxs=['bactic'])\n"
            "buf.replace('c', 'cc')\n"
            'assert list(buf.fence_spans) == [(2, 5), (9, 12)] and buf.has_fences\n'
            "assert 'numpy' not in sys.modules\n"
            'assert buf.fences.tolist() == [[2, 5], [9, 12]]\n'
            "assert 'numpy' in sys.modules"
        )
        assert 'srsly' not in loaded
