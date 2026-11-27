# Changelog

All notable changes to `my-basis` are documented here.
The first tag, `0.2.0`, closed out a multi-month typing/subpackage overhaul that landed while the version stayed pinned at `0.1.0`.
Where a change is a behavior break rather than an internal fix, it's called out explicitly; mechanism and rationale live in the cited commit bodies, not repeated here.

## [Unreleased]

## [1.5.0] — prepared, unpublished

- Add `FrozenModel`, `ClosedModel` and `ArbitraryModel` to `my.types` (and `my`), three Pydantic bases for the `model_config` blocks that projects write by hand: `frozen=True`; `frozen=True` with `extra='forbid'`; and `arbitrary_types_allowed=True`. Pydantic merges the configs of base classes, so a subclass that sets another option such as `strict=True` keeps the base's settings, and a model that needs both the first and the third inherits `class X(FrozenModel, ArbitraryModel)`.
- Add `ut.posix_iso(val=None, *, z=False, timespec='auto')`, the ISO 8601 text of `ut.posix(val)`. `ut.posix_iso()` is the current time in UTC with the `+00:00` offset, and `z=True` ends it with `Z` instead.
- Add `ut.sha256_json(value, *, ensure_ascii=True, newline=False)`, the hex SHA-256 of `ut.canonical_json(value)`. With `ensure_ascii=False, newline=True` it is byte-identical to the hand-written `sha256((json.dumps(value, ensure_ascii=False, separators=(',', ':'), sort_keys=True) + '\n').encode()).hexdigest()`, and a table of digests in the tests pins that form and the other option sets. It refuses NaN and infinities, as `canonical_json` does.
- Add `env.live(key, default='')`, which reads the process environment as it is now. `env.get` keeps its cache and its copy taken at import, so a variable set after import (by `os.environ`, or a test's `setenv`) is not seen by it. `live` sees it at once, interpolates `$VAR` against the live environment as `get` does, and does not see a value stored with `env.set`.
- Add the new calls to the `adopt-my-basis` skill's opportunity map.

## [1.4.1] — prepared, unpublished

- Name the right process in the error that `Command.execute(check=True)` raises on a pipe. `check` tests the last process's code, but the `subprocess.CalledProcessError` carried the first process's argv and both processes' stderr, so it could name a command that had exited 0. Its `cmd`, `output` and `stderr` now describe the last process alone, the one that reported the code. A first process that fails while the last succeeds still returns code 0 and raises nothing, as in a shell without `pipefail`, and the returned `err` of a pipe still joins both stderr streams. Calls without `check`, `out` redirects and `TimeoutExpired`, which already named the process that overran, are unchanged. The `check` option arrived in 1.4.0, which is unpublished.

## [1.4.0] — prepared, unpublished

- Read JSON floats exactly. `ut.from_json` (and so `ut.from_file`, `ty.from_json` and every `.json` load) returned some decimals one unit in the last place off, because the fast decoder behind `srsly` is only exact when asked: `0.5196` loaded as `0.5196000000000001`. It now matches `json.loads` on every number, and the 65 of 658 tracked JSON files in `~/my/ai` that differed now match. **Behavior change:** a float that was off by one unit now loads as the double its text spells. The exact decoder refuses doubles below the normal range and past the largest one (`5e-324`, `1e400`); a document that holds one falls back, whole, to the previous mode and loads as before (`0.0`, `inf`). A lone `-` still raises.
- Add `yaml_version='1.1'` to `ut.from_yaml` and `ty.from_yaml` for files written for `PyYAML`. The default stays YAML 1.2, which differs from `yaml.safe_load` (YAML 1.1) on unquoted scalars: `0892667311` and `080` are integers in 1.2 and strings in 1.1, and `yes`, `no`, `on` and `off` are strings in 1.2 and booleans in 1.1. Quoted values read the same in both. The 1.1 reader also takes `y` and `n` as booleans, which `PyYAML` does not. An unknown version raises `ValueError`.
- Add `ut.sha256(data)`, the hex SHA-256 of bytes, UTF-8 text, or a `Path` read in chunks, and `ut.canonical_json(value, *, ensure_ascii=True, indent=None, newline=False)`, sorted-key JSON that is compact or indented, with NaN and infinities refused, written by the standard library so the bytes are pinned. They replace the hand-rolled `hashlib.sha256` and `json.dumps(sort_keys=True, separators=(',', ':'))` helpers that repositories copy.
- Give `Command.execute` the keyword-only `timeout`, `check`, `env`, `input` and `binary`, and `Command.run` the same as `_timeout`, `_check`, `_env`, `_input` and `_binary` (the underscore keeps them apart from command flags, as with `exa`'s `_cwd`). A timeout raises `subprocess.TimeoutExpired` and `check` raises `subprocess.CalledProcessError`. `binary` returns the new `Command.BytesResult`, raw and unstripped; calls that pass none of them behave and return as before. `execute_async` is unchanged.
- Add the new calls to the `adopt-my-basis` skill's opportunity map.

## [1.3.0] — prepared, unpublished

- Make `from my.regex import RegexStore` cheap to import. It no longer loads numpy, pandas, dateutil or srsly, and `my.typing`, `my.caches`, asyncio and `unittest` stay unloaded until a call needs them. On myForm's format path the import adds 25 ms where it added 85 ms (241 modules become 54), and `from my import ut` adds 11 ms where it added 19. `tests/test_lean_regex_import.py` fails if any of them comes back.
- Track `Buffer` fences in a sorted list of `(start, end)` tuples, found by bisection, instead of a numpy array. Fence-bounded iteration (`skip_fenced`) is about 2.5 times faster and `_is_fenced` lookups 14 to 19 times faster. Building and editing fenced buffers cost the same within noise, with one exception: editing a buffer that holds some 700 fences, one edit at a time, is 11% slower, because the later fences now shift in a Python loop rather than as a vector. Spans that a caller assigns (`fences=`) are sorted and merged where they overlap, so lookups still answer for the union of what was given.
- Keep every reader of `Buffer.fences` working. It is now a property that returns a new integer array of shape `(n, 2)` (numpy is imported on that first read), and `buffer.fences = spans` and `Buffer(text=..., fences=spans)` still accept arrays or pairs. `fence_spans` and `has_fences` are unchanged, and the stored list is the new `Buffer.fence_table`. **Behavior change:** the array is a snapshot, so editing it in place no longer edits the buffer; assign a new one instead. numpy stays a declared dependency for that view.
- Load `my.typing` on first use in `Span` (any construction but `Span._fast`), in `Predicate` (and so `MatchData`, whose plain construction never needs it) and in `RegexStore`'s group-spec assertions, instead of at import. `FileCache` imports srsly (which itself imports numpy) at its first read or write; the dateutil fallback in `cast`, asyncio in `IterUtils.get_first`, `SystemUtils.exa`, `Command.execute_async` and `cast`, and `unittest.mock` in `SystemUtils.mock_if_uninstalled` are each imported by the call that needs them.

## [1.2.6] — prepared, unpublished

- Reduce `Buffer` construction overhead while keeping its pair cache independent per instance.
- Make `ut` self-sufficient: importing only `from my import ut` no longer leaves `ut.serialize`, `ut.to_json`, `ut.to_yaml`, `ut.to_toml` and the other `Typist`-backed helpers raising `AttributeError: Utils has no attribute ty`. They resolve the shared `Typist` on first use through `ut.typist()`, which imports `my.typing` itself, so `import my` stays cold.
- Document the datetime contract of `Typist.serialize`: aware datetimes are converted to UTC and written without an offset marker, and `cases=` keeps an offset per call. Default output is unchanged.
- Accept `send_to_logfire=False` in the telemetry destination guard of `ut.setup_logging` and `ut.setup_fire_logging`. It never exports, so it is narrower than the default `'if-token-present'`; `True`, `0`, `None` and every other value stay rejected. Callers such as `means-bank` that pass `False` no longer crash at startup. `setup_logging` then skips Logfire entirely, without the "Remote telemetry setup failed" warning that a missing destination would have raised on every start.

## [1.2.5] — 2026-10-31

- Preserve escaped actual LF and other literal whitespace during regex AST tokenization and `<|>` factoring. Tokenization now retains unmatched source fragments instead of silently turning an incomplete expression into a different pattern; compiler validation remains authoritative.

## [1.2.4] — 2026-10-31

- Preserve caller order and external backtracking in `RegexStore`'s `<|>`/`compose_tree` optimizer. **Behavior change:** it no longer silently sorts alternatives or makes short-first prefixes greedy; order literal dictionaries longest first when that is the intended search/replacement policy.
- Reuse the existing regex AST/tree factoring for eligible finite literals, sets and plain groups. Captures, assertions, wildcard/repeated/lazy syntax, atomic commitments and unsupported syntax retain ordinary ordered composition. Literal punctuation remains escaped when moved into a set.
- Propagate known compiler flags through composition and `define`; full-fold ignore-case, reverse, verbose, locale and fuzzy modes conservatively keep ordinary alternation. String-composition callers can pass eventual compiler flags with the optional `flags=` keyword.

## [1.2.3] — 2026-10-30

- Invalidate Buffer's cached bracket pairs after `set`, `sub`, and every public mutation.
- Reset fence ranges after whole-buffer replacement, so later matching uses the current text.
- Inherit shared Markdown defaults in development hooks.

This compatible fix release contains the changes since v1.2.2 only.
Publish from the reviewed landed commit after its exact-head main pipeline is green; the operator alone plays the manual `Publish PyPI` job after inspecting artifacts.
Earlier entries below retain their historical unreleased classification.

## Earlier unreleased entries (historical)

### `MY_REGEX_TIMEOUT` sets the regex deadline

- `Buffer`, `RegexStore` and `Filesystem` take their `REGEX_TIMEOUT` from one value, read once from
  the `MY_REGEX_TIMEOUT` environment variable when `my.infra.constants` is imported. It is a positive,
  finite number of seconds and defaults to 10.0. Any other value, including an empty string, raises
  `ValueError` at import. A batch caller on a busy machine can now lift the deadline with the
  variable instead of assigning a module global.

### `Buffer` regex replacement keeps its context, and `rgx_iterator` ends on empty matches

- `Buffer.replace()` with a compiled pattern expanded its template by matching the pattern again on the
  isolated matched text, so a lookbehind, lookahead, `\B`, `\b` or `^` saw the wrong context and the
  replacement silently did nothing. It now expands the template against the original match.
- `Buffer.rgx_iterator()` never moved past a zero-width match in its default mode, so `\b` on a plain
  buffer yielded the same empty match forever. It now steps one character past an empty match, as the
  fenced branch already did, and stops at the end of the text.

### `flexcast` rebuilds NamedTuple targets positionally, not first-field-bound

The wave-2 pydantic 2.13.5 / Python 3.14 re-locks (Sublime 4213's plugin host) exposed a positional-rebuild bug in the cast engine: `Transform._finalize` constructed the target with `t1.main(data)`, so a NamedTuple target rebuilt from a normalized sequence bound the whole sequence to its first declared field.
With field defaults the construction quietly "succeeded" -- `ty.flexcast((2, 3), Move)` returned `Move(depth=[2, 3], place=0)` -- while without defaults the constructor's `TypeError` accidentally pushed the cast to a candidate that unpacked, which is why only defaulted NamedTuple fields (e.g. `CommandArguments` unions with tuple members) mangled.

- NamedTuple targets (tuple subclasses with `_fields`) now rebuild one argument per declared
  field, for list/tuple/iterator-shaped data; a wrong-arity sequence declines like any other
  invalid construction, so `flexcast` falls back to the original input instead of
  reinterpreting it.
- Plain `tuple` targets (`tuple.__init__` takes an iterable) and every non-tuple path
  construct exactly as before.

### absorbed mySublimeBasis's `Utils` superset, lazy-imported the channel gap

Sublime Text 4213's plugin host runs Python 3.14 and provisions packages outside `uv`/PyPI; the Package Control channel doesn't carry `srsly`, `tomli-w`, or `unidecode` for 3.14 yet, so `import my` needed to stop requiring them eagerly before mySublimeBasis's own migration could adopt this package's `Utils` facade in place of its local copy.

- `srsly`, `tomli_w`, and `unidecode` (all unconditional dependencies, not optional extras)
  now import lazily on first use, through a shared `_UtilsBase._optional_import()` helper that
  raises a clear `ImportError` naming the missing library. `SystemUtils.YAML_CONFIG`'s eager
  class-body `CustomYaml()` instantiation is now a cached, lazily-built accessor
  (`_yaml_config()`) for the same reason.
- `TextUtils.regex_dict()` gained mySublimeBasis's `rgx_dict` superset: `{{.name}}`
  back-references to earlier entries in the same call, `sep`-joined list values, and a
  positioned diagnostic on compile failure, alongside new `safe_compile()`/`_debug_rgx_dict()`
  methods -- the existing signature keeps working unchanged for current callers.
- Upstreamed from mySublimeBasis, each with its ported ST test suite: a shell-exec family
  (`SystemUtils.ex`/`exa`/`execute`/`execute_async`/`_clean_shell_args`) and `milliseconds`;
  text-casing (`TextUtils.TextCase`/`recase`/`from_pascal`/`to_pascal`); `IterUtils.sorted_insert`/
  `groupby`/`locate`; `SemanticUtils.plural`; and `Multiplex` (a singleton stdout/stderr tee
  writer, pure stdlib) as the new, eagerly-exposed `my.infra.Multiplex`.

### 1.0 candidate hardening

- `RegexStore` now preserves externally compiled flags through construction, import, union, and debugging; refuses dependent composition that would silently discard out-of-band flags; keeps ordered-router first-match semantics; and applies the configured timeout to substitution as well as matching.
- Persistence and text surgery now preserve their public contracts across nested filesystem concatenation, `FileCache` index flushing, headerless/frontmatter-bearing Markdown, and explicit opt-in fenced `Buffer` replacement. `Filesystem.compile_rgx()` now fails loudly outside its documented non-root POSIX grammar instead of partially matching URI, UNC, or drive-root text.
- Runtime coercion closes ambiguous edges in string predicates, enum normalization, `Typist` polarity/default handling, and late transform registration while continuing to catch only the explicit `Decline` protocol.
- The full test suite was normalized around parameter tables and a maximum two-level name shape. A deterministic AST audit now reports exact/minimum case counts and fails closed on naming depth, collection shadowing, syntax errors, uncollectable `Test*` constructors, malformed literal parametrization, and import-section drift.
- Added `my-basis-adopt`: a packaged beginner-facing agent skill and safe CLI that scans one repository into a content-hashed intake, records an explicitly authorized `--target-python` modernization instead of dead-ending on the old floor, guides an evidence-bound refactor proposal, highlights bounded `RegexStore` opportunities, captures atomic copy-ready patches, validates the result against the live tree, and renders MyST, standalone HTML, or Typst/PDF merge-and-revision handoffs.
- Folded the independent `@dtm/basis` Typst package into top-level `typst/` with its complete history, MIT boundary, POSIX installer, hermetic compile/envelope test, and `typst-v*` release namespace. Python wheel/sdist gates prove that `typst/` is excluded while the adoption skill is included.
- Release CI now consumes exact-SHA test images, exercises the real Python 3.12 dependency floor and supported-version matrix, verifies the lock and built artifacts, keeps PyPI publishing protected/manual, and gives Typst its own pinned official-image gate.

### Python floor lowered to 3.12, with a real version matrix

`requires-python` is now `>= 3.12` (was `>= 3.13`), and the suite runs against **3.12, 3.13, and 3.14** on every pipeline.

- **The whole cost was 24 PEP 696 type-parameter defaults across 7 modules** — every other PEP 695 construct (191 generic `def`/`class` declarations, 38 `type` aliases) is 3.12-native.
  Aliases whose defaults are load-bearing (`StructT[V]` and `Pred[V]` are both subscripted below full arity) moved to the explicit `TypeVar`/`TypeAliasType` form with `typing_extensions`, so no subscript arity changed.
  The rest sat on *function* type parameters, where a default only steers inference.
- `TypeIs` and `TypeVar.has_default()`/`__default__` now come from `typing_extensions` (already a direct dependency) rather than the 3.13 stdlib.
- **No dependency floor moved.** `uv sync --resolution lowest-direct` on 3.12 resolves and passes.
- New `task test:matrix`, `task test:floor`, and `task eval:typecheck:matrix`; `pyrefly`'s `python-version` is now the *floor*, where version-gated diagnostics actually surface.

### Fixed

- **`typist.cast` dispatched transforms in an undefined order.** Candidate specificity is a *partial* order, and it was being sorted with a `cmp_to_key` comparator that returns `0` for *incomparable* (not merely equal) entries — an intransitive comparator, for which `list.sort` guarantees nothing.
  The order therefore depended on Timsort's internal merge sequence: the identical registry and comparator ranked `(list -> str)` differently on 3.12 and 3.13, demoting `_vec_to_string` from first to ninth so `cast([], str)` returned `'{}'` instead of `'[]'`.
  Candidates are now ranked by a total key (how many rivals each is strictly narrower than, then registration index), which is stable across interpreters by construction.
  This was latent on *every* version, not a 3.12 quirk — a new invariant test shows the old ordering was wrong for 7 of 8 representative casts, far more than the three the suite happened to catch.
- `cast('<unrecognized word>', bool)` returned `None` instead of falling back to Python truthiness.
  `_string_to_scalar` declined, and the result depended on `_object_to_model` reaching `bool(text)` — which only works where `inspect.signature(bool)` succeeds, i.e. 3.13+ (CPython gave `bool` a text signature).
  The truthiness fallback is now explicit in `_string_to_scalar`.

### Infrastructure

- The CI image no longer pins `UV_NO_MANAGED_PYTHON=1` / `UV_PYTHON_DOWNLOADS=never`.
  `never` blocks even an *explicit* `uv python install`, so a single image could not serve a matrix; it is now `manual` plus `python-preference=system`, which keeps the baked-in interpreter as the default and still refuses *silent* downloads.
  Mirrored into the corpus `pyrepo` template, alongside a new `pymax` answer that drives the matrix (`pymax == pyver` means no matrix job at all, so single-version repos render exactly as before).
- Re-locking for the new floor upgraded `pyrefly` 1.0.0 -> 1.1.1, which surfaced four latent diagnostics that had nothing to do with the floor itself; they are fixed rather than pinned around.
  `Markdown.add_node` now takes a covariant `Sequence[Markdown]` instead of an invariant `list[Markdown]`, so passing `parse()`'s `list[Self]` is no longer a type error (it also accepts tuples now); two no-op `cast('Self', ...)` calls in `MyEnum.__add__`/`__sub__` are gone; and `IterUtils`'s `Container()` match arm carries an explicit suppression documenting that the branch is live at runtime and covered by tests, whatever the declared union says.

The documentation campaign: every non-trivial public feature now carries an executed, doctest-locked example (roughly 330 `Examples:` blocks across ~700 rendered signatures), the README is rewritten around a full export map, and the campaign's verification pass surfaced a batch of small correctness fixes, each landed with a regression test.

### Documentation

- Docstrings normalized package-wide to the house Google style, with a single canonical reST-literal example shape; the handful of pre-existing examples (some rendering broken through `eval-rst`) were folded into it.
- Every docs leaf page now lists its methods explicitly in source order with section groups mirroring the source banners; the `cast`/`check`/`match` chambers and `Metatype` gained their own pages instead of hiding behind `Typist`.
- A new `tests/test_examples.py` sweeps every module's doctests as part of the ordinary suite, so an example that stops matching reality fails CI rather than rotting silently; connection-gated examples opt out inline via `# doctest: +SKIP`.
- README rewritten for the released library: a grouped more-itertools-style table of the full public surface (linked into the rendered docs), a seven-stop subpackage tour with executed snippets, and corrected caveats (`requires-python >= 3.13`, live `py.typed` badge).

### Fixed

- `SystemUtils.confirm(default_no=True)` returned the *inverse* of the user's answer; answering `y` now confirms, and empty input falls to the default.
- `IterUtils.exclusive_elements` dropped every value present in `rhs` instead of subtracting per-occurrence; it is now the ordered multiset difference its docs always described.
- `SemanticUtils.roman_to_decimal` crashed with `KeyError` on lowercase numerals despite a case-insensitive validation regex; it now parses either case.
- `FileCache`'s JSON name index required whitespace after the colon, which its own default (srsly) writer never emits -- shards written by `_default_writer` re-indexed as empty on a fresh instance, making persisted items silently unreachable.
- `Command.exa(..., _cwd=...)` silently dropped the working-directory override unless an `Options` instance was already passed alongside it.
- `ty.invocable`/`ty.invoke` always failed for functions from modules using `from __future__ import annotations` (PEP 563 string annotations were compared as the literal `str` type); signatures are now resolved with `eval_str=True`, falling back gracefully for names that only exist under `TYPE_CHECKING`.
- `TypeCast.read_scalars(..., bool)` returned raw regex match objects instead of booleans.
- `Filesystem.is_relative_to` used a string-prefix check, so sibling directories sharing a prefix (`/srv/app2` vs `/srv/app`) counted as nested; it now compares whole path segments.
- `GoogleSheet.mtime` lacked the `@_import_guard` decorator, hitting a mock instead of the actionable `[google]`-extra `ImportError` its siblings raise.
- `TypeMatch.is_map_type`/`is_struct_type` overloads subscripted `type[]` with parametrized aliases, which the typing spec disallows (and which broke autodoc signature rendering); they now narrow to the bare base classes.

**Release-history correction (2026-07-23).**
The change set below was prepared as `0.9.0` on 2026-07-20, but no `v0.9.0` tag or PyPI release was created; `0.8.4` remains the latest public release.
These changes therefore remain part of `[Unreleased]` and will ship with the eventual 1.0.

This release-readiness change set contains reproduced security and correctness fixes (each landed with a regression test), the `py.typed` marker, a lazy import facade that roughly halves the module count of a bare `import my`, and dependency/packaging cleanup.

### Security

- Removed a shell-injection RCE from `SystemUtils.print_in_color()` and `Command.execute()`/`execute_async()`: caller text was interpolated into a `shell=True` command string, so `$(...)`/backtick payloads executed.
  Both now run via an explicit argv with no shell (`create_subprocess_exec` on the async path).
- Enforced the `RegexStore` timeout on `Filesystem`'s raw-pattern search, which had bypassed the guard and could hang on a catastrophic-backtracking pattern.
- `Markdown` header scanning is now fence-aware: a `#` comment inside a fenced code block is no longer mistaken for a header.
- Cache pruning (`Cache`/`NestedCache`) is concurrency-safe -- it snapshots keys and `pop(..., None)`s instead of deleting while iterating.
- Telemetry defaults deny content capture, and the shared Logfire/OpenTelemetry setup no longer leaks a privacy boundary.

### Changed

- The `apis` and `files` facade leaves now load lazily (PEP 562 `__getattr__`): a bare `import my` no longer imports them or runs `apis`'s import-time side effects, cutting `import my` from ~1690 to ~1440 modules (~18% faster).
  One consequence: `Environment` snapshots `os.environ` on first `env` access rather than at `import my`.
  `from my import env` / `Markdown` / etc. are unchanged; `from my import *` and `hasattr(my, name)` still force the lazy names to load.
- The infra Jinja environment is likewise built on first `get_template()` / `JINJA` access instead of at import, so a bare `import my` no longer imports `jinja2` or stats the templates directory.
- **Breaking (pre-1.0):** renamed the generic type aliases `_Func`/`_Map`/`_Vec`/`_Struct` to `FuncT`/`MapT`/`VecT`/`StructT`, so no leading-underscore names appear in `__all__`.
- `ty.cast` no longer splits scalar strings on delimiters in container casts: `cast('a,b,c', list[str])` is `['a,b,c']`, not `['a', 'b', 'c']` (explicit over implicit).
- **Breaking:** two-digit apostrophe-years now pivot at 50 -- `'YY` greater than 50 resolves to the 1900s (`'99` -> 1999), 50 or below to the 2000s (`'50` -> 2050); previously every `'YY` became `20YY`.
- **Breaking (packaging):** the bundled resource package is nested under `my` (`my.data`) and no longer installs a top-level `data` namespace, closing a site-packages name collision.
  Resources are still reached through `INFRA_PATHS.data`; only code that imported the top-level `data` package directly is affected.
- `mdformat-front-matters` moved from the `[myst]` extra to core `dependencies`: `Markdown.render()`'s default template emits YAML frontmatter, so the plugin is required for correct core rendering (see Fixed).

### Fixed

- `Markdown.render(fix=True)` no longer breaks on a core-only install: the default template emits a `---...---` frontmatter block and `mdformat` raises on the then-unavailable `front_matters` extension; the plugin is now a core dependency.
- The optional-dependency `ImportError`s name the correct extra with an install hint: `GoogleSheet` reports `[google]` (was a copy-pasted `[metrics]`), `MetricUtils` reports `[metrics]`, both without the bogus `utils.` prefix.
- `ty.cast` coerces the element type in the scalar-wrap fallback (`cast('3', list[int])` -> `[3]`, not `['3']`), unwraps `Annotated[...]` targets (was returning `None`), and declines cyclic data with `Decline` instead of a bare `RecursionError`.
- `Markdown` notes/frontmatter now render instead of being silently discarded (they were emitted outside the Jinja block under `{% extends %}`).
- `NestedCache` propagates its configured `max_size`/`bucket_size` to child caches.
- `PickleCache.write()` is atomic (temp file + `os.replace`), with the pickle trust boundary documented.
- `Environment.set()` clears its cache for a previously-unset key (a set-after-absent key stayed stale).
- `MyEnum.write()` preserves empty-string member values.
- `SyntaxUtils.nested_replace()` reports `False` when it cannot mutate a tuple (it always returned `True`).
- `MetricUtils.setup_metrics()` no longer crashes clearing a non-empty metrics directory, and sub-millisecond durations are recorded instead of dropped.
- `SystemUtils` logging uses a module logger (not root), accepts `**kwargs`, and materializes `map` messages to strings.
- The `year` regex and the ISO-date `y` block are open through the 21st century (dates from 2027/2030 onward match again); `md_url` captures targets with balanced inner parens.
- The `regex-storefront` console script no longer crashes on construction (mutable-default `RegexStore`).

### Added

- `my/py.typed` marker: the `Typing :: Typed` classifier is now true, so consumers' type checkers read basis's types instead of `Any`.
- `FileCache.delete()` for single-item removal.

### Removed

- Unused core dependencies `identify`, `toolz`, `tqdm`; `dotenv` repinned to `python-dotenv`.
- Dead `Idx`/`IdxSpec` modules and the `my.text`/`my.type` deprecation shims.

### Docs / CI

- README corrected: PyPI publication status, dependency scale, the flagship `cast` example, and the restored PyPI badges.
- `task docs` builds again (added `sphinx.ext.intersphinx` and its mapping).
- The Publish job asserts the git tag matches the `pyproject` version.
- Documented the intentional `utils = Utils` aggregation (`my.utils` is the facade class, deliberately shadowing the submodule) and pinned it with a guard test, so it is not "de-shadowed" by mistake.
- Documented the five optional extras (`metrics`/`google`/`myst`/`terminal`/`aiohttp`) in the README with an install table.
- Added the missing `apis.Filesystem` and `types.Platform` reference pages; the `Typist` page now renders its inherited `cast`/`check`/`match` methods.
- Corrected the subpackage dependency-tree docstring (added the `infra` root and the `apis`→`regex` / `regex`→`typing` edges).

### Tests

- Hardened the 0.8.3 performance/security claims with real coverage: `Buffer`'s `REGEX_TIMEOUT` firing, `md_url` ReDoS resistance, `pair_list()` cache invalidation, and console-script smoke tests.
- Made the suite hermetic (`conftest` no longer writes under `~/local/logs`) and stopped the `Environment` tests leaking classvar state across the run.

## [0.8.3] - 2026-07-11

Performance and security release for wikiparse polish wave 2.

### Performance

- `Span._fast(a, b)` trusted constructor bypassing all type coercion and validation for hot iterators (Buffer, MatchData). +45% throughput in wikiparse.
- `Buffer._version` counter + `_pair_cache` dict + `pair_list()` cached method for read-only pair iteration.
- `raw_pair_iterator` gained `strict: bool = True` parameter for cached/non-strict modes.
- `_shift_pair_cache` method for incremental cache updates (infrastructure, not yet enabled).

### Security

- `REGEX_TIMEOUT = 10.0` guard on Buffer's 3 hot iterator `rgx.search()` calls (ReDoS protection).
- Fixed `md_url` ReDoS vulnerability (cubic backtracking on spaces) via possessive `*+` quantifiers in `common_rgxs.py`.

## [0.8.2] - 2026-07-11

Release-machinery and README polish; no library behavior changes.

### CI/CD

- Added a PyPI OIDC trusted-publishing job and expanded the project URLs.
- Decoupled Publish from Evaluate, capped job timeouts, and skipped lint on tag pipelines.
- Normalized `.gitlab-ci.yml` to the house yamlfmt (4-space indent).

### Fixed

- `Predicate`: removed the `serialize` advertisement and its dead xfail tests.

### Docs

- README: dropped stray backticks, fixed the badges, removed the `{align}` directive, and added the logo.

## [0.8.1] - 2026-07-10

First PyPI release (`pip install my-basis`).

### Fixed

- `Markdown.walk()` now honors its documented `-1` unlimited-depth sentinel: the recursion guard excluded `-1`, silently capping every default `walk()`/`tree`/`prose_tree` traversal at two levels.
  Consumers that walked deep documents (e.g. wikiparse's nested `###` subsections) saw nodes below level 2 skipped.

### Packaging

- Declared `license = "MPL-2.0"` (SPDX) and `license-files` in `pyproject.toml` so the published wheel carries the license metadata that was previously only in the `LICENSE` file.

## [0.2.0] - 2026-07-02

### Subpackage & module renames

`my.text` split three ways: regex symbols (`RegexStore`, `RegexParser`, etc.) moved to `my.regex`; `Buffer`/`Span` moved to `my.types`; `Markdown` moved to `my.files`.
`my.type` was renamed wholesale to `my.typing`.
Both old import paths still work via deprecation shims (`my/text/__init__.py`, `my/type/__init__.py`) that re-export the current surface and raise a `DeprecationWarning` on import -- migrate off them before they're removed.
Not every old symbol has a shim: `my.text`'s `atom`/`debug_regex` free functions and `my.type`'s `TimeType` alias had no unambiguous modern equivalent and were dropped outright; see the shim docstrings for the full accounting.

Within `my.typing`, three files were also renamed to a shorter, chamber-oriented convention: `typecast.py` -> `cast.py`, `typecheck.py` -> `check.py`, `typematch.py` -> `match.py`.
The old names survive **only** as the unchanged `TypeCast`/`TypeCheck`/`TypeMatch` class exports from `my.typing` -- there are no `my.typing.typecast` (etc.) modules to import from anymore.

### Chamber decomposition: `Typist` -> `MyType` + cast/check/match

The monolithic `Typist` class is now a thin composition of three chambers -- `TypeCast`, `TypeCheck`, `TypeMatch` -- plus a separate `MyType` model representing a parsed type expression as an introspectable node (`.main`, `.args`, `.root`).
The public singleton `ty = typist = Typist.inst()` and its `ty.cast(...)` / `ty.check(...)` / `ty.match(...)` surface are unchanged; what changed is internal structure -- each chamber gets its own test module (`tests/typing/test_cast.py`, `test_check.py`, `test_match.py`) in place of one shared `test_Typist.py`.

### `Decline` exception protocol replaces `suppress(Exception)` dispatch

The cast dispatch loop used to wrap every candidate transform in `suppress(Exception)`, so a transform that genuinely crashed on its input was indistinguishable from one that deliberately declined to handle it -- both silently advanced to the next candidate.
A new `Decline` exception (`my/typing/_common.py`) splits the two apart: a transform that cannot handle a `(source, target)` pair raises `Decline` (or returns `None`, still honored), and only `Decline` is caught before moving on.
This drove 608 previously-swallowed latent crashes per green test run down to 0, and the suite got roughly 30% faster as a side effect.

### TypeVar and union cast semantics changed (behavior break)

Constrained `TypeVar`s (e.g. `TypeVar('T', int, str)`) now resolve to the **union of all constraints**, not an arbitrary single member.
`TypeVar`s with a union bound (`TypeVar('T', bound=int | str)`) resolve to that union directly.
Union cast members are now ranked by **fitness** instead of reverse declaration order, fixing a latent bug where a truthy `bool` could get mis-cast ahead of a better-fitting member, and a `TypeError` in `sort_options`.
If any call site relied on "first union member wins" ordering or on a constrained/bound TypeVar resolving to a single type, re-check it. (`d8c8d3a`, `834c91c`)

### PEP 695 generic parsing

Bare `TypeVar`s and `TypeVarTuple`/`ParamSpec` parameters now resolve and classify correctly instead of raising or misclassifying by dead attribute names, so PEP 695 generic classes (`class Foo[T]: ...`) parse cleanly through `MyType`.

### `pyrefly` typecheck gate

Static type checking is now enforced via `pyrefly check`, baselined under `[tool.pyrefly]` / `[tool.pyrefly.errors]` in `pyproject.toml` and wired into CI (`.gitlab-ci.yml`'s `Evaluate Python` job) and `AGENTS.md`.
The baseline is 0 errors with 77 findings downgraded to `warn` (not silenced) across documented categories -- see the comment block above `[tool.pyrefly]` for the full breakdown.
`my/types/Idx.py` and `my/types/IdxSpec.py` are excluded from the gate entirely (unfinished, imports a pre-rename package name); their fate is a separate, later decision.

### Removed

- The `sql` optional-dependency extra and its `sqlalchemy` dependency.
- `my.types.MyEnumRow`, an unused `sqlmodel`-era row-mapping helper.

### Fixed

- `[tool.pytest]` in `pyproject.toml` isn't a section pytest reads -- only `[tool.pytest.ini_options]` is, so `testpaths` was silently ignored.
  Fixing the header also activated a new `timeout = 15` (via `pytest-timeout`): any test exceeding 15s now fails fast with a stack trace instead of hanging until an infinite loop/recursion gets OOM-killed.
