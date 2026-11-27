# my-basis opportunity map

Use this as a map, not a replacement quota.
In structural mode, however, deliberately follow a confirmed duplicate through the whole module so one abstraction retains ownership.
Inspect local behavior and tests before accepting any signal.
Deterministic opportunity detection focuses on regex and Sublime seams.
Treat other rows as manual review categories.

| Local shape                                                                                                                                       | Candidate                                                         | Adopt when                                                                                                                                                       | Decline or defer when                                                                                                                              |
| ------------------------------------------------------------------------------------------------------------------------------------------------- | ----------------------------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------- |
| repeated partitions, searches, deduplication, mapping                                                                                             | `ut` / `IterUtils`                                                | semantics match and remove a local helper                                                                                                                        | the helper is domain-specific or the dependency cost dominates                                                                                     |
| sequential text cleanup and parsing                                                                                                               | `ut` / `TextUtils`                                                | operations already match the documented order                                                                                                                    | Unicode, transliteration, or whitespace behavior differs                                                                                           |
| runtime coercion and validation                                                                                                                   | `ty`, `MyType`, `AutocastModel`                                   | untyped boundaries need explicit coercion                                                                                                                        | static types or Pydantic validation already express the contract                                                                                   |
| a `model_config` of `frozen=True`, of `frozen=True` with `extra='forbid'`, or of `arbitrary_types_allowed=True`                                   | `FrozenModel`, `ClosedModel`, `ArbitraryModel`                    | the model sets only those options, or adds others (`strict=True`) that merge with the base's                                                                     | the config sets `extra='allow'`, `populate_by_name`, or another option the bases do not cover                                                      |
| enum, span, predicate, buffer, or identifier scaffolding                                                                                          | `MyEnum`, `Span`, `Predicate`, `Buffer`, `UniqueId`               | local type duplicates the same public behavior                                                                                                                   | serialization, ordering, or identity semantics differ                                                                                              |
| repeated filesystem serialization                                                                                                                 | `ut.from_file`, `ut.to_file`, `fs`                                | formats and error behavior match                                                                                                                                 | atomicity, permissions, or transaction semantics are specialized                                                                                   |
| `hashlib.sha256(...).hexdigest()` of bytes, text, or a file; `json.dumps(sort_keys=True, separators=(',', ':'))` for a digest or a signed payload | `ut.sha256`, `ut.sha256_json`, `ut.canonical_json`                | the call hashes `bytes`, UTF-8 `str`, or a `Path`, or writes sorted, compact (or `indent=`) JSON with no `default=` hook, or hashes that JSON (`ut.sha256_json`) | the hash covers a stream or a non-UTF-8 encoding, the JSON needs `default=`, custom separators, or NaN, or the output is for people (`ut.to_json`) |
| `datetime.now(UTC)`, `.isoformat()`, or `.replace('+00:00', 'Z')` on an aware UTC time                                                            | `ut.posix`, `ut.posix_iso`                                        | the instant is UTC, and the text is ISO 8601 with `+00:00` or a trailing `Z`                                                                                     | the time is naive local time, or the text is a file stamp such as `%Y%m%dT%H%M%S`                                                                  |
| YAML written for PyYAML read through `ut.from_yaml`                                                                                               | `ut.from_yaml(..., yaml_version='1.1')`                           | unquoted leading-zero identifiers or `yes`/`no` must stay text                                                                                                   | quoting the values is cheaper, or the file uses `y`/`n` as strings                                                                                 |
| shell string construction, or `subprocess.run` with `timeout=`, `check=`, `env=`, `input=` or bytes output                                        | `Command.run` (`_timeout`, `_check`, `_env`, `_input`, `_binary`) | argv stays structured; errors are `subprocess.TimeoutExpired` and `CalledProcessError`                                                                           | the call needs a shell, streamed output, handle redirection, or process-group control                                                              |
| environment configuration                                                                                                                         | `env`, `env.live`                                                 | values are startup configuration, or are read through `env.live` where a test or caller may change them                                                          | a value is written to `os.environ`, the whole environment is copied, or a secret holds a literal `$`                                               |
| bounded caches                                                                                                                                    | `Cache`, `FileCache`, `PickleCache`                               | lifecycle and pruning behavior match                                                                                                                             | encryption, atomicity, TTL, or durability requirements differ                                                                                      |
| Markdown structure                                                                                                                                | `Markdown`                                                        | headings must be fence-aware and round-trip                                                                                                                      | only a tiny, well-bounded transform is needed                                                                                                      |
| observability plumbing                                                                                                                            | `MetricUtils`                                                     | the repository already accepts the optional extra                                                                                                                | failure-path or core tools require near-zero dependencies                                                                                          |
| related or generated regex patterns                                                                                                               | `RegexStore`, `MatchData`                                         | they form a grammar, router, or repeated transform                                                                                                               | the pattern is isolated and obvious                                                                                                                |
| copied general utilities inside an adapter                                                                                                        | canonical `my` API plus a thin adapter                            | one shared owner removes parallel structures                                                                                                                     | behavior is editor- or framework-specific                                                                                                          |

## Required preflight

1. Read `requires-python` and supported runtime documentation.
2. Inspect `git status`, linked worktrees, and local coordination notes.
3. Identify direct and transitive dependencies.
4. Run the installed-version probe after any lock refresh.
5. Confirm `intake.commands.candidate_native_gates` against repository instructions
   and CI, then find any missing test, lint, typecheck, build, or docs commands.
6. Identify latency-sensitive imports and failure paths before adding imports.

Typical probes:

```sh
git status --porcelain=v2 --branch
git worktree list --porcelain
uv tree --package my-basis --invert
uv run python -c "import importlib.metadata as m; print(m.version('my-basis'))"
rg -n -g '*.py' '^(from my|import my|import re|import regex)|re\.(compile|search|match|sub)'
```

Do not execute these blindly when the target uses a different package manager or its agent instructions specify another gate.

## Evidence rules

For machine-enforced evidence, every `proposed` or `implemented` change cites at least one intake-relative path and that entry's full-file SHA-256.
A `signal_id` is optional.
When present, the signal must cite the same path.
Line numbers, symbols, and excerpts are useful narrative context but are not proposal-v2 evidence fields.
Always state the required behavior contract.

Report explicit reasons for deliberate non-changes.
Prefer a partial adoption with crisp boundaries over a broad mechanical rewrite.
