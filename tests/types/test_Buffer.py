############
### HEAD ###
############
### STANDARD
from collections import deque
from typing import Any
import itertools as it
import functools as ft
import importlib
import pickle
import time

### EXTERNAL
import pytest as pyt
import numpy as np
import regex as re

### INTERNAL
from my.types import Span
from my.types.Buffer import Buffer, PairMode
from ..conftest import boolmap, Patch

############
### DATA ###
############
cls = Buffer
DefBuf = ft.partial(Buffer.new, fence_rgxs=['bactic'])


############
### BODY ###
############
class TestBuffer:
    @pyt.mark.parametrize('text', ['test string', ['test string']])
    def test_factory(self, text: Any):
        assert cls.new(text).serialize() == 'test string'

    @pyt.mark.parametrize(
        'text, expected',
        [
            ('`0`1`34`6`7`', ['`0`', '`34`', '`7`']),
            ('01```\n23456\n```789', ['```\n23456\n```']),
            ('01`\n23456\n`789', []),
            ('01`3`5`7`9', ['`3`', '`7`']),
            ('`0`1```\n23456\n```78`9`', ['`0`', '```\n23456\n```', '`9`']),
            ('`12``56`', ['`12`', '`56`']),
        ],
    )
    def test_build_fences(self, text: str, expected: list[str]):
        buf = DefBuf(text)
        assert list(it.starmap(buf.slice, buf.fences.tolist())) == expected

    @pyt.mark.parametrize(
        'text, rgxs, expected',
        [
            ('`0`1`34`6`7`', ['bactic'], ['`0`', '`34`', '`7`']),
            ('`0`1`34`6`7`', [], []),
            ('[0]1[34]6[7]', ['arrays'], ['[0]', '[34]', '[7]']),
            ('0[1[34]6]7', ['arrays'], ['[1[34]6]']),
        ],
    )
    def test_build_custom_fences(self, text: str, rgxs: list[str], expected: list[str]):
        buf = cls.new(text, fence_rgxs=rgxs)
        assert list(it.starmap(buf.slice, buf.fences.tolist())) == expected

    @pyt.mark.parametrize(
        'text, replacement, expected',
        [
            ('01`34`67`89`', ('`34`', ''), '0167`89`'),
            ('01`34`67`89`', ((2, 6), ''), '0167`89`'),
            ('01`34`6677`89`', ('6677', '66667777'), '01`34`66667777`89`'),
            ('0`23`5', ('23', '`23`'), '0``23``5'),
            ('0`2345`7', ('ABC', 'XYZ'), '0`2345`7'),
        ],
    )
    def test_replace(
        self, text: str, replacement: tuple[str | tuple[int, int], str], expected: str
    ):
        buf = DefBuf(text)
        buf.replace(*replacement, 5)
        assert str(buf) == expected

    @pyt.mark.parametrize(
        'span, expected',
        boolmap(
            true=[
                Span(0, 3),
                Span(2, 3),
                Span(2, 6),
                Span(6, 11),
                Span(8, 99),
            ],
            false=[
                Span(0, 2),
                Span(1, 7),
                Span(6, 8),
                Span(11, 99),
            ],
            base_type=Span,
        ),
    )
    def test_is_fenced(self, span: Span, expected: bool):
        buf = DefBuf('01`34`67`9`')
        assert buf._is_fenced(span) == expected

    @pyt.mark.parametrize(
        'text, mode, expected',
        [
            ('one {{ two }} three', 'all', [' two ']),
            ('one {{ {{ nested }} base }} three', 'all', [' nested ', '  base ']),
            ('one {{ {{ nested }} base }} three', 'roots', [' {{ nested }} base ']),
            ('one {{ {{ nested }} base }} three', 'leaves', [' nested ']),
            (
                'abc {{Small|Ruth Kinna (2019){{Sfn|Kinna|2019|p=97}}}} xyz',
                'all',
                ['Sfn|Kinna|2019|p=97', 'Small|Ruth Kinna (2019)'],
            ),
            (
                '{{small|{{large|{{huge|text!}}}}}}',
                'all',
                ['huge|text!', 'large|', 'small|'],
            ),
        ],
    )
    def test_pair_iterator(self, text: str, mode: PairMode, expected: list[str]):
        buf = DefBuf(text)
        rgx = re.compile(r'(?P<start>{{)|(?P<end>}})')
        for (span, _, body, _), exp in zip(buf.pair_iterator(rgx, mode), expected, strict=True):
            assert body == exp
            buf.drop(span)

    @pyt.mark.parametrize(
        'text, rgx, expected',
        [
            ('xx0x9xx', r'0.*?9', ['0x9']),
            ('xx0x90xx9x', r'0.*?9', ['0x9', '0xx9']),
            ('xx0x09xx9x', r'0.*?9', ['0x09']),
        ],
    )
    def test_rgx_iterator(self, text: str, rgx: str, expected: list[str]):
        buf = DefBuf(text)
        for match, exp in zip(buf.rgx_iterator(rgx), expected, strict=True):
            assert match[0] == exp
            buf.drop(match.span())

    @pyt.mark.parametrize(
        'text, fence_rgxs, skip_fenced, rgx, expected',
        [
            ('a1 a2', [], False, r'a\d', ['a1', 'a2']),
            ('a1 `a2` a3', ['bactic'], None, r'a\d', ['a1', 'a2', 'a3']),
            ('a1 `a2` a3', ['bactic'], False, r'a\d', ['a1', 'a2', 'a3']),
            ('a1 `a2` a3', ['bactic'], True, r'a\d', ['a1', 'a3']),
            ('`a1 a2` a3', ['bactic'], True, r'a\d', ['a3']),
            ('a1 [a2] `a3` a4', ['arrays', 'bactic'], True, r'a\d', ['a1', 'a4']),
            ('a1 [a2] `a3` a4', ['arrays'], True, r'a\d', ['a1', 'a3', 'a4']),
            ('a1 <code>a2 a3</code> a4', [r'<code>.+?</code>'], True, r'a\d', ['a1', 'a4']),
            (
                'a1 <code>a2 a3</code> a4',
                [r'<code>.+?</code>'],
                False,
                r'a\d',
                ['a1', 'a2', 'a3', 'a4'],
            ),
            ('`a1`', ['bactic'], True, r'(?=a)', []),
        ],
    )
    def test_rgx_iterator__fences(
        self,
        text: str,
        fence_rgxs: list[str],
        skip_fenced: bool | None,
        rgx: str,
        expected: list[str],
    ):
        """Test historical all-match iteration and explicit fence protection."""
        buf = cls.new(text, fence_rgxs=fence_rgxs)
        matches = (
            buf.rgx_iterator(rgx)
            if skip_fenced is None
            else buf.rgx_iterator(rgx, skip_fenced=skip_fenced)
        )
        assert [match[0] for match in matches] == expected

    @pyt.mark.parametrize(
        'text, fence_rgxs, expected',
        [
            ('a1 `a2` a3', ['bactic'], 'X `a2` X'),
            ('a1 [a2] a3', ['arrays'], 'X [a2] X'),
            ('a1 [a2] `a3` a4', ['arrays', 'bactic'], 'X [a2] `a3` X'),
            ('a1 [a2] `a3` a4', [], 'X [X] `X` X'),
        ],
    )
    def test_replace__fences(self, text: str, fence_rgxs: list[str], expected: str):
        """Test that pattern replacement explicitly opts into fence protection."""
        buf = cls.new(text, fence_rgxs=fence_rgxs)
        buf.replace(re.compile(r'a\d'), 'X')
        assert str(buf) == expected

    @pyt.mark.parametrize(
        'text, rgx, expected',
        [
            ('one two', r'\b', [(0, 0), (3, 3), (4, 4), (7, 7)]),
            ('ab', r'x*', [(0, 0), (1, 1), (2, 2)]),
            ('', r'', [(0, 0)]),
            ('a1 b2', r'(?=\d)', [(1, 1), (4, 4)]),
        ],
    )
    def test_rgx_iterator__zero_width(self, text: str, rgx: str, expected: list[tuple[int, int]]):
        """An empty match is yielded once, then the search moves on and ends with the text."""
        matches = it.islice(cls.new(text).rgx_iterator(rgx), len(expected) + 5)
        assert [match.span() for match in matches] == expected

    @pyt.mark.parametrize(
        'text, rgx, new, expected',
        [
            # Context outside the match: lookbehind, lookahead and `\B`
            ('ab ab', r'(?<=a)b', 'X', 'aX aX'),
            ('ab ac', r'a(?=b)', 'X', 'Xb ac'),
            ('xy', r'\By', 'X', 'xX'),
            # The template still expands groups
            ('k1 k2', r'k(\d)', r'v\1', 'v1 v2'),
            # Empty matches insert once each
            ('one two', r'\b', '|', '|one| |two|'),
            ('a\nb', r'(?m)^', '> ', '> a\n> b'),
            ('abc', r'(?=b)', '-', 'a-bc'),
        ],
    )
    def test_replace__regex_context(self, text: str, rgx: str, new: str, expected: str):
        """A pattern replacement matches in the whole text, not in the isolated match."""
        buf = cls.new(text)
        buf.replace(re.compile(rgx), new)
        assert str(buf) == expected

    def test_rgx_iterator__recursive(self):
        buf = DefBuf('start [WORD1] middle [WORD3] end')
        for match in buf.rgx_iterator('arrays', True):
            span = match.span()
            text = match[0][1:-1]
            if text == 'WORD1':
                buf.replace(span, '[here is WORD2 right here]')
            elif text == 'here is WORD2 right here' or text == 'WORD3':
                buf.drop(span)
            else:
                raise ValueError(f'Unexpected match: {text}')
        assert buf.text[0] == 'start  middle  end'

    @pyt.mark.parametrize(
        'method_name',
        ['rgx_iterator', 'raw_pair_iterator', 'find_chads'],
    )
    def test_regex_timeout__guards_hot_iterators(self, patch: Patch, method_name: str):
        """`REGEX_TIMEOUT` really aborts catastrophic backtracking in each hot iterator.

        basis-T1 item 1: `Buffer.REGEX_TIMEOUT` guards 3 `rgx.search()` call sites (ReDoS
        protection) -- `rgx_iterator`, `raw_pair_iterator` (which also drives `pair_iterator`/
        `pair_list`/`find_pair_match`), and `find_chads`. This proves the guard is real, not
        just declared: with the module constant patched low, feeding a genuinely catastrophic
        pattern (`(a|a)+b`, confirmed separately to still be running past 2s with no `timeout=`
        at all) raises `TimeoutError` well within the patched deadline instead of hanging.
        """
        # `import my.types.Buffer as x` (and pytest's dotted-string `setattr` form, which
        # resolves the same way) would bind to the `Buffer` *class* here, not the module --
        # `my/types/__init__.py` re-exports `Buffer` under the submodule's own name, shadowing
        # it on the `my.types` package. `importlib.import_module` bypasses that.
        buffer_module = importlib.import_module('my.types.Buffer')
        patch.setattr(buffer_module, 'REGEX_TIMEOUT', 0.2)

        evil = re.compile(r'(a|a)+b')
        buf = cls.new('a' * 30 + '!')
        method = getattr(buf, method_name)

        start = time.monotonic()
        with pyt.raises(TimeoutError):
            list(method(evil))
        assert time.monotonic() - start < 5, 'timeout should fire well before this bound'

    @pyt.mark.parametrize(
        'source, span, delta, expected_pre, expected_post',
        [
            # Basic case
            (
                [Span(0, 2), Span(3, 5), Span(6, 8)],
                Span(4, 5),
                -1,
                [Span(0, 2)],
                [Span(5, 7)],
            ),
            # Insertion
            (
                [Span(0, 3), Span(3, 5), Span(6, 8)],
                Span(3, 3),
                4,
                [Span(0, 3)],
                [Span(7, 9), Span(10, 12)],
            ),
            # A span straddling the reference belongs to neither side
            (
                [Span(0, 2), Span(3, 7), Span(9, 11)],
                Span(5, 6),
                2,
                [Span(0, 2)],
                [Span(11, 13)],
            ),
            # An empty span at the insertion point is counted once, before the edit
            (
                [Span(0, 3), Span(3, 3), Span(3, 5)],
                Span(3, 3),
                2,
                [Span(0, 3), Span(3, 3)],
                [Span(5, 7)],
            ),
            # No shift when the length is unchanged, and nothing to split when there are no spans
            ([Span(0, 2), Span(4, 6)], Span(2, 3), 0, [Span(0, 2)], [Span(4, 6)]),
            ([], Span(2, 3), 5, [], []),
        ],
    )
    def test_split_spans(
        self,
        source: list[Span],
        span: Span,
        delta: int,
        expected_pre: list[Span],
        expected_post: list[Span],
    ):
        pre, post = cls._split_spans(list(map(tuple, source)), Span(span), delta)
        assert pre == list(map(tuple, expected_pre))
        assert post == list(map(tuple, expected_post))

    @pyt.mark.parametrize(
        'text, new, old, expected',
        [
            # Update outside any fence
            ('This is some text with `code` block', 'sample', 'some', ['code']),
            # Overlaps w/ fence
            ('This is some `code` block', 'special c', 'some `c', []),
            ('This is some `code` block', 'ode block', 'ode` block', []),
            # Within fence
            ('This is some `code` block', 'java', 'code', ['java']),
            # Removes fence(s)
            ('This is some `code` block', ' ', '`code`', []),
            ('This is some `code1` and `code2` block', ' ', '`code1` and `code2`', []),
            # Adds fence(s)
            ('This is some ', ' `code`', (9, 10), ['code']),
            ('This is some ', ' some `code1` and `code2`', (9, 10), ['code1', 'code2']),
            # Update multiple fences
            ('This is `code1` and `code2` here', 'updated content', '`code1` and `code2`', []),
            ('This `code1` and `code2` here', '---', 'de1` and `co', ['co---de2']),
            (
                '`code1` and `code2`',
                '...de1` `code3` `co...',
                'de1` and `co',
                ['co...de1', 'code3', 'co...de2'],
            ),
            # Update text before fences
            ('Prefix `code1` and `code2` suffix', 'Long ', (0, 0), ['code1', 'code2']),
            # Update edges
            ('This is `code`', ' more', (14, 14), ['code']),
            ('This has `code`', ' and more `stuff`', (15, 15), ['code', 'stuff']),
            ('`code` here', 'new', '`code`', []),
            # Update between adjacent fences
            ('This `code1``code2` here', ' and ', (12, 12), ['code1', 'code2']),
            # Update nested fence
            ('This ```outer `inner` code``` here', 'nested', 'inner', ['``outer `nested` code``']),
            ## EDGE CASES ##
            # Empty update (no change)
            ('This has `code` blocks', '', (0, 0), ['code']),
            # Empty buffer with update
            ('', '`code`', (0, 0), ['code']),
            # Update that deletes all text
            ('This has `code` blocks', '', 'This has `code` blocks', []),
        ],
    )
    def test_update_fences(self, text: str, new: str, old: tuple | str, expected: list[str]):
        buf = DefBuf(text)
        buf.replace(old, new)
        assert list(it.starmap(buf.slice, buf.fences)) == [f'`{s}`' for s in expected]

    @pyt.mark.parametrize(
        'pos, expected',
        [
            # Before, at the start of, inside, and at the end of the first fence `(2, 6)`
            (0, False),
            (1, False),
            (2, True),
            (5, True),
            (6, False),
            # Between the fences, then the second fence `(8, 11)`
            (7, False),
            (8, True),
            (10, True),
            (11, False),
            (99, False),
        ],
    )
    def test_is_fenced__positions(self, pos: int, expected: bool):
        buf = DefBuf('ab`cd`ef`g`h')
        assert list(buf.fence_spans) == [Span(2, 6), Span(8, 11)]
        assert buf._is_fenced(pos) is expected

    @pyt.mark.parametrize(
        'span, expected',
        [
            (Span(0, 2), False),
            (Span(1, 3), True),
            (Span(6, 8), False),
            (Span(5, 7), True),
            (Span(7, 9), True),
            (Span(11, 12), False),
        ],
    )
    def test_is_fenced__spans(self, span: Span, expected: bool):
        """A span is fenced when either of its ends is."""
        assert DefBuf('ab`cd`ef`g`h')._is_fenced(span) is expected

    def test_is_fenced__unconfigured(self):
        """Without a fence regex nothing is fenced, even where explicit spans were given."""
        buf = cls(text=['0123456789'], fences=[(1, 4)])
        assert buf.has_fences
        assert not buf._is_fenced(2)

    def test_fences__array_view(self):
        buf = DefBuf('ab`cd`ef`g`h')
        assert buf.fences.tolist() == [[2, 6], [8, 11]]
        assert buf.fences.shape == (2, 2)
        assert buf.fences.dtype.kind == 'i'

        # The array is a snapshot: later edits shift the buffer's fences, not the array in hand.
        snapshot = buf.fences
        buf.replace((0, 0), 'xyz')
        assert snapshot.tolist() == [[2, 6], [8, 11]]
        assert buf.fences.tolist() == [[5, 9], [11, 14]]

    def test_fences__empty_array_view(self):
        buf = DefBuf('plain text')
        assert buf.fences.shape == (0, 2)
        assert not buf.has_fences

    @pyt.mark.parametrize(
        'spans',
        [
            pyt.param(np.array([[1, 4], [6, 8]]), id='array'),
            pyt.param([[1, 4], [6, 8]], id='lists'),
            pyt.param([(1, 4), (6, 8)], id='tuples'),
            pyt.param([Span(1, 4), Span(6, 8)], id='spans'),
        ],
    )
    def test_fences__accepts_any_pairs(self, spans: Any):
        """Fences go in through the constructor or by assignment, and are stored as plain ints."""
        built = cls(text=['0123456789'], fences=spans)
        assigned = cls(text=['0123456789'])
        assigned.fences = spans
        for buf in (built, assigned):
            assert buf.fence_table == [(1, 4), (6, 8)]
            assert all(type(v) is int for pair in buf.fence_table for v in pair)
            assert list(buf.fence_spans) == [Span(1, 4), Span(6, 8)]
            assert buf.fences.tolist() == [[1, 4], [6, 8]]

    @pyt.mark.parametrize(
        'spans, expected',
        [
            pyt.param([(6, 8), (1, 4)], [(1, 4), (6, 8)], id='unsorted'),
            pyt.param([(1, 5), (3, 7), (9, 10)], [(1, 7), (9, 10)], id='overlapping'),
            pyt.param([(1, 9), (2, 3)], [(1, 9)], id='nested'),
            pyt.param([(1, 3), (3, 5)], [(1, 3), (3, 5)], id='adjacent-stay-apart'),
            pyt.param([(3, 3), (3, 5)], [(3, 3), (3, 5)], id='empty-before-span'),
            pyt.param([], [], id='none'),
        ],
    )
    def test_fences__explicit_spans_are_sorted_and_merged(
        self, spans: list[tuple[int, int]], expected: list[tuple[int, int]]
    ):
        """Lookups bisect the table, so what a caller gives must still answer for its union."""
        built = cls(text=['0123456789'], fence_rgxs=['bactic'], fences=spans)
        assigned = DefBuf('0123456789')
        assigned.fences = spans
        for buf in (built, assigned):
            assert buf.fence_table == expected
            assert [buf._is_fenced(x) for x in range(10)] == [
                any(a <= x < b for a, b in spans) for x in range(10)
            ]

    def test_memcopy__fences_are_independent(self):
        buf = DefBuf('a `b` c')
        copy = buf.memcopy()
        assert copy.fence_table == buf.fence_table
        assert copy.fence_table is not buf.fence_table

        copy.replace('a', 'longer')
        assert buf.fence_table == [(2, 5)]
        assert copy.fence_table == [(7, 10)]

    def test_update_fences__leaves_earlier_readers_untouched(self):
        """Edits replace the fence table, so a reference taken before one stays consistent."""
        buf = DefBuf('a `b` c `d` e')
        before = buf.fence_table
        buf.replace('a', 'longer')
        assert before == [(2, 5), (8, 11)]
        assert buf.fence_table == [(7, 10), (13, 16)]

    @pyt.mark.parametrize(
        'text, old, new, diff, expected, fences',
        [
            # The whole text is replaced, and its one fence has only moved left
            ('xx `a` yy', (0, 9), 'z `a` yy', -1, 'z `a` yy', [(2, 5)]),
            # Both fences moved right by one
            ('p `a` q `b` r', (0, 13), 'pp `a` q `b` r', 1, 'pp `a` q `b` r', [(3, 6), (9, 12)]),
            # Only the first fence is inside the replaced span; the later one follows the length
            ('a `b` c `d` e', (0, 6), 'XX `b` ', 1, 'XX `b` c `d` e', [(3, 6), (9, 12)]),
            # A replaced string takes the same shortcut
            ('a `b` c', 'a `b`', 'aaa `b`', 2, 'aaa `b` c', [(4, 7)]),
        ],
    )
    def test_replace__diff_moves_fences_unrescanned(
        self,
        text: str,
        old: tuple[int, int] | str,
        new: str,
        diff: int,
        expected: str,
        fences: list[tuple[int, int]],
    ):
        """A caller that knows its fences survived can skip the rescan by giving their shift."""
        buf = DefBuf(text)
        buf.replace(old, new, diff=diff)
        assert str(buf) == expected
        assert buf.fence_table == fences
        assert buf.fence_table == buf._build_fences()

    @pyt.mark.parametrize(
        'text, chars, expected, fences',
        [
            ('` welcome` ', '` ', 'welcome', []),
            ('` welcome` ', '`', ' welcome` ', []),
            (' `one` `two` ', ' ', '`one` `two`', ['one', 'two']),
            (' `one` `two` ', '', '`one` `two`', ['one', 'two']),
            ('`one` `two`', '`', 'one` `two', [' ']),
        ],
    )
    def test_strip(self, text: str, chars: str, expected: str, fences: list[str]):
        buf = DefBuf(text)
        buf.strip(chars)
        assert str(buf) == expected
        assert list(it.starmap(buf.slice, buf.fences)) == [f'`{f}`' for f in fences]

    @pyt.mark.parametrize(
        'text, span, new, spacing, expected',
        [
            ('ab', Span(1, 2), 'c', 0, 'a c'),
            ('a b', Span(2, 3), 'c', 0, 'a c'),
            ('a,b!', Span(2, 3), 'c', 0, 'a,c!'),
            ('ab', Span(1, 2), 'c', 1, 'a\nc'),
            ('a\nb\nc', Span(2, 3), 'X', 1, 'a\nX\nc'),
            ('ab', Span(1, 2), 'c', 2, 'a\n\nc'),
            ('a\nb', Span(2, 3), 'X', 2, 'a\n\nX'),
            ('', Span(0, 0), ['a', 'b'], 0, 'a b'),
            ('', Span(0, 0), ['a', 'b'], 1, 'a\nb'),
            ('', Span(0, 0), ['a', 'b'], 2, 'a\n\nb'),
            ('abc', Span(1, 2), '', 0, 'ac'),
            ('abc', Span(1, 2), [], 2, 'ac'),
        ],
    )
    def test_write(
        self,
        text: str,
        span: Span,
        new: str | list[str],
        spacing: int,
        expected: str,
    ):
        """Test the space, line, and blank-line separation policies."""
        buf = cls.new(text)
        buf.write(span, new, spacing)
        assert str(buf) == expected

    @pyt.mark.parametrize('spacing', [-1, 3])
    def test_write__invalid_spacing(self, spacing: int):
        """Test that only the three documented spacing modes are accepted."""
        with pyt.raises(AssertionError, match=f'Invalid spacing: {spacing}'):
            cls.new('ab').write(Span(1, 2), 'c', spacing)

    @pyt.mark.parametrize(
        'text, pos, expected',
        [
            # Trailing cases
            ('line1', 0, (0, 5)),
            ('line1', 2, (0, 5)),
            ('line1', 4, (0, 5)),
            ('line1\nline2', 5, (6, 11)),
            ('line1\nline2', 10, (6, 11)),
            # Terminated cases
            ('a\nb\nc\n', 0, (0, 1)),
            ('a\nb\nc\n', 1, (2, 3)),
            ('a\nb\nc\n', 2, (2, 3)),
            ('a\nb\nc\n', 3, (4, 5)),
            ('a\nb\nc\n', 4, (4, 5)),
            ('a\nb\nc\n', 5, (6, 6)),
            # Empty lines
            ('\n', 0, (1, 1)),
            ('a\n\nb', 0, (0, 1)),
            ('a\n\nb', 1, (2, 2)),
            ('a\n\nb', 2, (3, 4)),
            ('a\n\nb', 3, (3, 4)),
            # Edge cases
            ('\nline1', 0, (1, 6)),
            ('\nline1', 1, (1, 6)),
            ('\n\nline1', 0, (1, 1)),
            ('\n\nline1', 1, (2, 7)),
        ],
    )
    def test_linespan(self, text: str, pos: int, expected: tuple[int, int]):
        y0, y1 = expected

        buffer = cls.new(text)
        x0, x1 = buffer.linespan(pos)
        assert (x0, x1) == (y0, y1)
        assert x0 - 1 <= pos < x1

        # Verify that the span actually contains the line
        line = text[x0:x1]
        assert line == '\n' or '\n' not in line

    def test_linespan__oob(self):
        buffer = cls.new('line1')
        with pyt.raises(AssertionError, match='Position -1 is out of bounds'):
            buffer.linespan(-1)
        with pyt.raises(AssertionError, match='Position 5 is out of bounds'):
            buffer.linespan(5)

        empty_buffer = cls()
        with pyt.raises(AssertionError, match='Position 1 is out of bounds'):
            empty_buffer.linespan(1)

    def test_pair_list__returns_correct_pairs(self):
        """`pair_list()` materializes the same tuples as iterating `pair_iterator()` directly."""
        rgx = re.compile(r'(?P<start>{{)|(?P<end>}})')
        text = 'a {{ b }} c {{ d }} e'
        expected = list(cls.new(text).pair_iterator(rgx))

        result = cls.new(text).pair_list(rgx)
        assert result == expected
        assert [body for _, _, body, _ in result] == [' b ', ' d ']

    def test_pair_list__caches_by_identity(self):
        """Repeated calls with the same pattern/mode/bounds return the identical cached list."""
        rgx = re.compile(r'(?P<start>{{)|(?P<end>}})')
        buf = cls.new('a {{ b }} c')

        first = buf.pair_list(rgx)
        second = buf.pair_list(rgx)
        assert first is second

    @pyt.mark.parametrize('subclass', [False, True])
    def test_pair_list__cache_is_independent_per_instance(self, subclass: bool):
        class ChildBuffer(cls):
            pass

        buffer_type = ChildBuffer if subclass else cls
        first = buffer_type.new('a {{ b }} c')
        second = buffer_type.new('a {{ b }} c')
        rgx = re.compile(r'(?P<start>{{)|(?P<end>}})')
        pairs = first.pair_list(rgx)

        assert first.pair_list(rgx) is pairs
        assert first._pair_cache is not second._pair_cache
        assert not second._pair_cache
        assert second.pair_list(rgx) == pairs
        first.drop(pairs[0][0])
        assert first.pair_list(rgx) == []
        assert second.pair_list(rgx) == pairs

    def test_pair_list__cache_copy_and_serialization(self):
        buf = cls.new('a {{ b }} c')
        rgx = re.compile(r'(?P<start>{{)|(?P<end>}})')
        pairs = buf.pair_list(rgx)
        shallow = buf.model_copy()
        deep = buf.model_copy(deep=True)
        restored = pickle.loads(pickle.dumps(buf))

        assert shallow._pair_cache is buf._pair_cache
        assert deep._pair_cache is not buf._pair_cache
        assert deep.pair_list(rgx) == pairs
        assert restored._pair_cache is not buf._pair_cache
        assert restored.pair_list(rgx) == pairs
        assert buf.model_dump() == restored.model_dump() == str(buf)
        deep.drop(pairs[0][0])
        assert deep.pair_list(rgx) == []
        assert buf.pair_list(rgx) is pairs

    @pyt.mark.parametrize(
        'text, replacement, expected',
        [
            # Lengthening, shortening, and same-length replacement
            ('(a)', '(bb)', [(Span(0, 4), '(', 'bb', ')')]),
            ('(long)', '(c)', [(Span(0, 3), '(', 'c', ')')]),
            ('(a)', '(b)', [(Span(0, 3), '(', 'b', ')')]),
            # Empty, clearing, and unchanged text
            ('', '(a)', [(Span(0, 3), '(', 'a', ')')]),
            ('(a)', '', []),
            ('', '', []),
            ('(a)', '(a)', [(Span(0, 3), '(', 'a', ')')]),
        ],
    )
    def test_set__cached_pairs(self, text: str, replacement: str, expected: list):
        rgx = re.compile(r'(?P<start>\()|(?P<end>\))')
        buf = cls.new(text)
        before = buf.pair_list(rgx)

        assert buf.set(replacement) is buf
        assert str(buf) == replacement
        assert len(buf) == len(replacement)
        after = buf.pair_list(rgx)
        assert after == expected
        assert list(buf.pair_iterator(rgx)) == expected
        assert buf.pair_list(rgx) is after
        if text != replacement:
            assert after is not before

    @pyt.mark.parametrize(
        'b0, b1, expected',
        [
            (0, -1, ['long', 'c']),
            (0, 6, ['long']),
            (10, -1, ['c']),
            (10, 13, ['c']),
        ],
    )
    def test_set__cached_pair_bounds(self, b0: int, b1: int, expected: list[str]):
        rgx = re.compile(r'(?P<start>\()|(?P<end>\))')
        buf = cls.new('(a)   (b)')
        buf.pair_list(rgx, b0=b0, b1=b1)

        buf.set('(long)    (c)')
        assert [body for _, _, body, _ in buf.pair_list(rgx, b0=b0, b1=b1)] == expected

    @pyt.mark.parametrize(
        'text, replacement, fences, bodies',
        [
            # Move, create, and remove fences containing delimiter pairs
            ('`(a)` (b)', '(long) `(c)`', [[7, 12]], ['long']),
            ('(a)', '`(bb)`', [[0, 6]], []),
            ('`(a)`', '(bb)', [], ['bb']),
            ('`(a)`', '', [], []),
            ('', '`(a)`', [[0, 5]], []),
            ('`(a)`', '`(a)`', [[0, 5]], []),
        ],
    )
    def test_set__fences(
        self, text: str, replacement: str, fences: list[list[int]], bodies: list[str]
    ):
        rgx = re.compile(r'(?P<start>\()|(?P<end>\))')
        buf = DefBuf(text)
        buf.pair_list(rgx)

        buf.set(replacement)
        assert buf.fences.tolist() == fences
        assert [body for _, _, body, _ in buf.pair_list(rgx)] == bodies
        assert [body for _, _, body, _ in buf.pair_iterator(rgx)] == bodies

    @pyt.mark.parametrize(
        'method, text, replacement',
        [
            # Whole-buffer resets discard explicit spans without a defining regex
            ('set', ' abc ', 'xyz'),
            ('set', ' abc ', 'longer replacement'),
            ('set', ' abc ', ' abc '),
            ('set', ' abc ', ''),
            ('clear', ' abc ', None),
            ('clear', '', None),
        ],
    )
    def test_mutators__explicit_fence_reset(self, method: str, text: str, replacement: str | None):
        buf = cls(text=[text], fences=np.array([[1, 4]]))

        if method == 'clear':
            result = buf.clear()
        else:
            assert replacement is not None
            result = buf.set(replacement)

        assert result is buf
        assert str(buf) == (replacement or '')
        assert buf.fences.shape == (0, 2)
        assert not buf.has_fences
        assert list(buf.fence_spans) == []

    @pyt.mark.parametrize(
        'method, text, argument, expected, fences, bodies',
        [
            # Clear populated and empty buffers
            ('clear', '(a) `(b)`', None, '', [], []),
            ('clear', '', None, '', [], []),
            # Strip default/custom characters, including fence removal
            ('strip', ' (a) `(b)` ', '', '(a) `(b)`', [[4, 9]], ['a']),
            ('strip', 'x(a)x', 'x', '(a)', [], ['a']),
            ('strip', '`(a)`', '`', '(a)', [], ['a']),
            ('strip', '(a)', '', '(a)', [], ['a']),
            ('strip', '   ', '', '', [], []),
            ('strip', '', '', '', [], []),
            # Dedent multiline text and preserve relative indentation
            ('dedent', '  (a)\n  `(b)`', None, '(a)\n`(b)`', [[4, 9]], ['a']),
            ('dedent', '  (a)\n    (b)', None, '(a)\n  (b)', [], ['a', 'b']),
            ('dedent', '(a)', None, '(a)', [], ['a']),
            ('dedent', '', None, '', [], []),
            # Append either supported operand type, including new/cross-boundary fences
            ('iadd', '(a)', '(bb)', '(a)(bb)', [], ['a', 'bb']),
            ('iadd_buffer', '(a)', '(bb)', '(a)(bb)', [], ['a', 'bb']),
            ('iadd', '(a)', ' `(bb)`', '(a) `(bb)`', [[4, 10]], ['a']),
            ('iadd', '`(a)', '`', '`(a)`', [[0, 5]], []),
            ('iadd', '(a)', '', '(a)', [], ['a']),
            ('iadd', '', '', '', [], []),
        ],
    )
    def test_mutators__cached_pairs(
        self,
        method: str,
        text: str,
        argument: str | None,
        expected: str,
        fences: list[list[int]],
        bodies: list[str],
    ):
        rgx = re.compile(r'(?P<start>\()|(?P<end>\))')
        buf = DefBuf(text)
        original = buf
        buf.pair_list(rgx)

        if method in ('clear', 'dedent'):
            result = getattr(buf, method)()
        elif method == 'strip':
            assert argument is not None
            result = buf.strip(argument)
        else:
            assert argument is not None
            buf += cls.new(argument) if method == 'iadd_buffer' else argument
            result = buf

        assert result is original
        assert str(buf) == expected
        assert buf.fences.tolist() == fences
        assert [body for _, _, body, _ in buf.pair_list(rgx)] == bodies
        assert buf.pair_list(rgx) == list(buf.pair_iterator(rgx))

    def test_iadd__invalid_operand(self):
        buf = DefBuf('(a)')
        with pyt.raises(TypeError, match='Cannot concatenate Buffer'):
            buf += 1  # type: ignore[unsupported-operation]
        assert str(buf) == '(a)'

    def test_pair_list__invalidates_on_mutation(self):
        """basis-T1 item 3: a version-bumping mutation forces a re-scan, not stale cached pairs.

        `Buffer._version` increments on every `_replace_span`, which also clears `_pair_cache`
        (see `_replace_span`) -- so a subsequent `pair_list()` call must recompute rather than
        return the pre-mutation list.
        """
        rgx = re.compile(r'(?P<start>{{)|(?P<end>}})')
        buf = cls.new('a {{ b }} c {{ d }} e')

        before = buf.pair_list(rgx)
        assert len(before) == 2
        version_before = buf._version

        # Drop the first pair entirely; this replaces a non-empty span, bumping `_version`.
        span, _, _, _ = before[0]
        buf.drop(span)
        assert buf._version != version_before

        after = buf.pair_list(rgx)
        assert after is not before
        assert len(after) == 1
        assert after[0][2] == ' d '

    # -----------------------------
    # `raw_pair_iterator` helpers
    # -----------------------------
    @pyt.mark.parametrize(
        'text, span, params, mode, starts_before, expected_action, starts_after',
        [
            # pos > b1 -> break
            ('abc', Span(0, 4), {}, 'all', [], 'break', []),
            # fenced -> continue
            ('`ab`', Span(1, 3), {}, 'all', [], 'continue', []),
            # is_complete -> yield self-closing pair
            ('<br/>', Span(0, 5), {'is_complete': 'x', 'start': None}, 'all', [], 'yield', []),
            # start delimiter -> push and continue
            (
                '{{',
                Span(0, 2),
                {'start': '{{', 'is_complete': None},
                'all',
                [],
                'continue',
                [Span(0, 2)],
            ),
            # end matching a start, mode 'all' -> yield
            (
                '{{}}',
                Span(2, 4),
                {'start': None, 'is_complete': None},
                'all',
                [Span(0, 2)],
                'yield',
                [],
            ),
            # end matching a start, mode 'leaves' with no remaining starts -> skip (non-leaf)
            (
                '{{ }}',
                Span(3, 5),
                {'start': None, 'is_complete': None},
                'leaves',
                [Span(0, 2)],
                'continue',
                [],
            ),
            # end matching a start, mode 'roots' with remaining starts -> skip (non-root)
            (
                '{{ {{ }}',
                Span(6, 8),
                {'start': None, 'is_complete': None},
                'roots',
                [Span(0, 2), Span(3, 5)],
                'continue',
                [Span(0, 2)],
            ),
        ],
    )
    def test_classify_pair_match(
        self,
        text: str,
        span: Span,
        params: dict[str, str | None],
        mode: PairMode,
        starts_before: list[Span],
        expected_action: str,
        starts_after: list[Span],
    ):
        """`_classify_pair_match` routes each regex hit to the correct loop action.

        Locks in the decomposition of `raw_pair_iterator` by exercising every branch of the
        classification helper: break (end bound), continue (fenced / start push / mode skip),
        yield (self-closing / matched end), and fall (unmatched end with empty stack).
        """
        buf = DefBuf(text)
        s0, pos = span
        starts: deque[Span] = deque(starts_before)
        b1 = len(buf)

        action, pair = buf._classify_pair_match(span, s0, pos, params, starts, mode, b1)
        assert action == expected_action
        assert list(starts) == starts_after
        if action == 'yield':
            assert pair is not None
            assert isinstance(pair, tuple)
            assert len(pair) == 2
        else:
            assert pair is None

    def test_classify_pair_match__yield_self_closing(self):
        """The self-closing branch yields a zero-length end span at the start's tail."""
        buf = DefBuf('<br/>')
        span = Span(0, 5)
        starts: deque[Span] = deque()
        params = {'is_complete': '<br/>', 'start': None}
        action, pair = buf._classify_pair_match(span, 0, 5, params, starts, 'all', len(buf))
        assert action == 'yield'
        assert pair == (span, Span._fast(5, 5))

    def test_classify_pair_match__yield_matched_end(self):
        """The matched-end branch yields (start, end) and pops the start stack."""
        buf = DefBuf('{{ }}')
        start_span = Span(0, 2)
        end_span = Span(3, 5)
        starts: deque[Span] = deque([start_span])
        params = {'start': None, 'is_complete': None}
        action, pair = buf._classify_pair_match(end_span, 3, 5, params, starts, 'all', len(buf))
        assert action == 'yield'
        assert pair == (start_span, end_span)
        assert len(starts) == 0

    def test_classify_pair_match__unmatched_end_raises(self):
        """An end delimiter with an empty start stack raises AssertionError (assertions on).

        When Python runs without ``-O``, the ``assert`` inside ``_classify_pair_match`` fires
        before the ``'fall'`` action can be returned. This locks in that the unmatched-end
        path is a hard error, not a silent skip, under normal execution.
        """
        buf = DefBuf('}}')
        starts: deque[Span] = deque()
        params = {'start': None, 'is_complete': None}
        with pyt.raises(AssertionError, match='unmatched end'):
            buf._classify_pair_match(Span(0, 2), 0, 2, params, starts, 'all', len(buf))

    @pyt.mark.parametrize('strict', [True, False])
    def test_unmatched_starts_error(self, strict: bool):
        """`_unmatched_starts_error` builds a descriptive message from the remaining stack."""
        buf = DefBuf('{{ {{ ')
        starts: deque[Span] = deque([Span(0, 2), Span(3, 5)])
        err_text = buf._unmatched_starts_error(starts)
        assert 'Found 2 unmatched starts' in err_text
