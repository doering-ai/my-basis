############
### HEAD ###
############
### STANDARD
from __future__ import annotations
from typing import (
    is_typeddict,
    cast as type_cast,
    ClassVar,
    Any,
    overload,
    IO,
    TypeVar,
    TypeVarTuple,
    ParamSpec,
    Literal,
    TYPE_CHECKING,
)
from collections.abc import (
    Callable,
    Iterable,
    Iterator,
    AsyncIterator,
    AsyncIterable,
    AsyncGenerator,
    ItemsView,
    Hashable,
    Mapping,
)
from collections import Counter, defaultdict, deque
from dataclasses import is_dataclass, Field
from datetime import date, datetime, time, timedelta, UTC
from enum import Enum, Flag, auto
from io import BytesIO
from types import FunctionType
import functools as ft
import contextlib as ctx
import itertools as it
import logging

### EXTERNAL
from typing_extensions import TypeForm
import pydantic as pyd
from pydantic.fields import FieldInfo
import more_itertools as mi
import regex as re

### INTERNAL
from ..infra.types import (
    TYPESET,
    _Iter,
    VecT,
    MapT,
    Stream,
    String,
    Scalar,
    Scalars,
    Time,
    Atom,
    Vec,
    Vecs,
    Iter,
    Map,
    Maps,
    Model,
    Struct,
    Func,
    Object,
)
from ..utils import ut
from .MyType import MyType
from ._common import ABSTRACT_GENERICS, Decline
from ._TypingBase import _TypingBase

from .match import tym
from .check import tyc

if TYPE_CHECKING:
    from my import Typist


class Empty(Enum):
    """Sentinel value for empty arguments."""

    EMPTY = auto()


empty = Empty.EMPTY

# Empty = type[inspect.Parameter.empty]
# empty = inspect.Parameter.empty

############
### DATA ###
############
logger = logging.getLogger()
_TY = TYPESET

#: NOTE: These two keep the lazy PEP 695 `type` form because their values forward-reference
#: `Transform` (defined far below). Their PEP 696 defaults (3.13 syntax) are dropped: both are
#: only ever used bare or at full arity, so the defaults were inert.
type TransformFn[T0, T1] = Callable[[Transform[T0, T1]], object | None]
type TransformEntry[T0, T1] = tuple[MyType[T0], MyType[T1], TransformFn[T0, T1]]
_TRANSFORMS: list[TransformEntry] = []

type CaseKey = type | Callable[[object], bool]  #:
type CaseVal = Callable[[object], Any]
type Case = tuple[CaseKey, CaseVal]
type BranchType = type | tuple[type, ...]


type AnyType[T] = TypeForm[T] | MyType[T]
type TypeParam = TypeVar | TypeVarTuple | ParamSpec
TypeParams = (TypeVar, TypeVarTuple, ParamSpec)

#: A `CastFlags.preset()` tier name, accepted anywhere a per-call `flags=` argument is -- see
#: `CastFlags.resolve`.
type CastPreset = Literal['strict', 'basic', 'flex']


_TRQUE: deque = deque()


############
### BODY ###
############
class TypeCast(_TypingBase):
    """Coerce data between arbitrary type pairs via a table of registered transforms.

    Casting routes through transforms keyed by (source, target) type bounds and tried from most-
    to least-specific; the first candidate that neither declines nor fails decides the result.
    `cast` is the primary entry point, with `multicast` and `flexcast` as convenience facades;
    the per-cast state lives in the ephemeral `Transform` class.

    Examples:
        Coerce stringly-typed data into shape::

            >>> from my import ty
            >>> ty.cast({'a': '1'}, dict[str, int])
            {'a': 1}
    """

    RGXS: ClassVar[dict[str, re.Pattern]] = ut.regex_dict(
        ### Atomic Types
        int=r'-?\d+',
        float=r'-?\d+(?:\.\d+)?',
        complex=r'-?\d+(?:\.\d+)?[jJ](?:\s*[+-]\s*\d+(?:\.\d+)?[jJ])?',
        bool=r'(?i:t(?:rue)?|y(?:es)?|no?|f(?:alse)?|enabled?|disabled?|on|off|[01])',
        bool_true=r'(?i:t(?:rue)?|y(?:es)?|enabled?|on|1)',
        datetime=r'\d\d(?:\d\d)?[-./]\d\d[-./]\d\d(?:\D\d\d:\d\d:\d\d(?:\.\d+)?)?',
        enum=r'<(?P<class>[_[:upper:]]\w*)\.(?:\|?(?P<member>[_A-Z\d]+))+: (?P<value>.+)>',
        csv=r'^(?P<w>\b\w+\b\s*)(?:(?P<d>[^\w\s]+)\s*(?P>w)(?:\g<d>(?P>w))*)?$',
        brackets=r'(?:^\w+: )?(\[(?:[^\[\\]++(?:\\.|(?1))?)*+\])',
        implicit=re.compile(
            ut.multi_rgx(
                r'^(\d+)-\1\d*',  # super->sub transformations are assumed
                r'11[12]-11[12]',  # str|byte -> str|byte is handled by internal machinery
                r'(12)\d*-\1\d*',  # Scalar -> Scalar
                r'(2[12])\d*-\1\d*',  # Vec and Map types handle intra-family conversions
            )
        ),
    )

    _SETUP: ClassVar[bool] = False

    @staticmethod
    def register[F: FunctionType](fn: F) -> F:
        """Register a function as a cast transform based on its type parameters.

        The decorated function declares its source and target bounds as PEP 695 type parameters
        (e.g. ``def _string_to_scalar[S: String, T: Scalar](self: Transform) -> ...``); the pair is
        inserted into the transform table just before any more-general entry, so specific
        transforms are always tried first. Definitions discovered during module import queue for
        the initial `setup`; later registrations install immediately and invalidate memoized
        dispatch candidates, so the next cast sees the extension.
        """
        if TypeCast._SETUP:
            TypeCast._register_impl(fn)
        else:
            _TRQUE.append(fn)
        return fn

    @classmethod
    def setup(cls) -> None:
        """Install every queued transform into the registry; only the first call has any effect."""
        if not cls._SETUP:
            while _TRQUE:
                cls._register_impl(_TRQUE.popleft())
            cls._SETUP = True

    @classmethod
    def _register_impl(cls, fn: TransformFn) -> None:
        """Install a transform in specificity order and invalidate dispatch memoization."""
        name = getattr(fn, '__name__', 'fn')
        ty_params = cls._get_type_params(fn)
        if len(ty_params) == 0:
            raise ValueError(
                f'Function {name} must have type parameters to register as a Cast transform.'
            )
        elif len(ty_params) == 2:
            _raw = [MyType.new(t) for _, t in ty_params]
            k0, k1 = _raw[0], _raw[1]
        else:
            _dtps = dict(ty_params)
            k0, k1 = _dtps.get('S', MyType()), _dtps.get('T', MyType())

        # Insert this just before any transform that is more general than it; drop duplicates
        cache = _TRANSFORMS
        pos = len(cache)
        for i, (_k0, _k1, _tr) in enumerate(cache):
            if _k0 == k0 and _k1 == k1:
                logger.warning(
                    f'({k0}, {k1}, {_tr.__name__}) already registered; cannot register {name}'
                )
                return
            elif _k0 in k0 or _k1 in k1:
                pos = i
                break
        cache.insert(pos, (k0, k1, fn))
        Transform._dispatch_candidates.cache_clear()

    @staticmethod
    def _get_type_params[F: FunctionType](fn: F) -> list[tuple[str, MyType]]:
        """Extract type parameters from a function's `__type_params__` attribute, if present."""
        raw: list[TypeParam] = list(getattr(fn, '__type_params__', []))
        ret: list[tuple[str, MyType]] = []
        for param in raw:
            name = param.__name__
            if isinstance(param, TypeVar):
                ret.append((param.__name__, MyType.new(param.__bound__)))
            elif isinstance(param, TypeVarTuple):
                ret.extend((f'{name}_{i}', MyType.new(e)) for i, e in enumerate(param))
        return ret

    # --------------
    # `*2` Interface
    # --------------
    @overload
    @staticmethod
    def cast[A, B](  # noqa: D418
        data: A,
        target: AnyType[B],
        default: B,
        *,
        flags: CastFlags | CastPreset | None = None,
    ) -> B:
        """Cast data to a target type with a default fallback."""

    @overload
    @staticmethod
    def cast[A, B, C](
        data: A,
        target: AnyType[B],
        default: C,
        *,
        flags: CastFlags | CastPreset | None = None,
    ) -> B | C: ...
    @overload
    @staticmethod
    def cast[A, B](
        data: A, target: AnyType[B], *, flags: CastFlags | CastPreset | None = None
    ) -> B | None: ...
    @overload
    @staticmethod
    def cast[A, B](
        data: A,
        *,
        source: AnyType[A],
        target: AnyType[B],
        flags: CastFlags | CastPreset | None = None,
    ) -> B | None: ...
    @overload
    @staticmethod
    def cast[A, B](
        data: A,
        target: AnyType[B],
        *,
        source: AnyType[A] | None = None,
        flex: Literal[True],
        flags: CastFlags | CastPreset | None = None,
    ) -> B | A: ...
    @staticmethod
    def cast[A, B](
        data: A,
        target: AnyType[B],
        default: B | None | Empty = empty,
        source: AnyType[A] | None = None,
        flex: bool = False,
        flags: CastFlags | CastPreset | None = None,
    ) -> B | A | None:
        """Cast data to the target type, trying registered transforms from specific to general.

        Args:
            data: The source data to cast.
            target: The target type to cast to.
            default: The default value to return if casting fails.
            source: An explicit type for the source data, inferred from `data` when omitted.
            flex: Whether to use "flexcasting", which falls back to the original input data
                rather than returning None.
            flags: An explicit `CastFlags` snapshot (or preset-level name) to use for this cast;
                `None` (the default) snapshots the global `Typist` singleton's current flags once,
                at this entry point, so the whole cast (and any nested casts it triggers) sees one
                consistent flag set even if the singleton is mutated mid-flight.
        Returns:
            The cast data on success; otherwise `default` (if given), the original `data` (if
            `flex` is set), or None.
        Raises:
            Decline: If the data contains a reference cycle, which cannot be cast.
        Examples:
            Coerce a stringly-typed record into shape::

                >>> from my import ty
                >>> ty.cast({'a': '1'}, dict[str, int])
                {'a': 1}
                >>> ty.cast('1, 2, 3', list[int])
                [1, 2, 3]
                >>> from datetime import date
                >>> ty.cast('2026-07-21', date)
                datetime.date(2026, 7, 21)

            A failed cast returns the default (if any), else None::

                >>> ty.cast('hello', int, 0)
                0
                >>> ty.cast('hello', int) is None
                True

            Tighten (or loosen) the leniency flags for just this call::

                >>> ty.cast('3', list[int])
                [3]
                >>> ty.cast('3', list[int], flags='strict') is None
                True
        """
        resolved = CastFlags.resolve(flags)
        try:
            res = Transform(data, target, source, flags=resolved)()
        except RecursionError as err:
            # Cyclic *data* (a dict/list containing itself) sends the eager, structural
            # `normalize()` walk in `Transform.__init__` into infinite recursion -- long before
            # any transform gets a chance to decline it. Surface the package's own "cannot cast"
            # signal (`Decline`, the same exception a transform raises to refuse a pair) instead
            # of letting a bare `RecursionError` blow past this boundary.
            raise Decline(f'cannot cast cyclic data to {target!r}') from err
        if res is not None:
            return res
        elif not isinstance(default, Empty):
            return default
        elif flex:
            return data

    @classmethod
    def multicast[B](
        cls, data: Iterable, target: AnyType[B], flags: CastFlags | CastPreset | None = None
    ) -> list[B | None]:
        """Cast each element of an iterable to `target`, preserving None elements.

        Args:
            data: The iterable whose elements to cast.
            target: The type each (non-None) element is cast to.
            flags: An explicit `CastFlags` snapshot (or preset-level name); resolved once here so
                every element casts against the same flag set. See `TypeCast.cast`.
        Returns:
            A list of cast elements, with None elements kept as-is.
        Examples:
            Cast elements individually, preserving None placeholders::

                >>> from my import ty
                >>> ty.multicast(['1', None, '3'], int)
                [1, None, 3]
        """
        resolved = CastFlags.resolve(flags)
        return [None if v is None else cls.cast(v, target, flags=resolved) for v in data]

    @classmethod
    def flexcast[A, B](
        cls, data: A, target: AnyType[B], flags: CastFlags | CastPreset | None = None
    ) -> B | A:
        """Cast `data` to `target`, falling back to the original data when the cast fails.

        Args:
            data: The source data to cast.
            target: The type to cast to.
            flags: An explicit `CastFlags` snapshot (or preset-level name). See `TypeCast.cast`.
        Returns:
            The cast value on success, otherwise the original `data` unchanged.
        Examples:
            Keep the original value when no coercion is possible::

                >>> from my import ty
                >>> ty.flexcast('42', int)
                42
                >>> ty.flexcast('hello', int)
                'hello'
        """
        return cls.cast(data, target, flex=True, flags=flags)

    @overload
    @classmethod
    def normalize(cls, data: String) -> str: ...
    @overload
    @classmethod
    def normalize[V](cls, data: VecT[V] | _Iter[V]) -> list[V]: ...
    @overload
    @classmethod
    def normalize[K: Hashable, V](cls, data: MapT[K, V]) -> dict[K, V]: ...
    @overload
    @classmethod
    def normalize[V](cls, data: V) -> V: ...
    @classmethod
    def normalize(cls, data: object) -> object:
        """Normalize the input data into a more workable form for casting.

        Strings decode to `str`, mappings (and item views) become dicts, and other iterables
        become lists; everything else passes through untouched.

        Examples:
            Collapse the many container interfaces down to a few workable ones::

                >>> from my import ty
                >>> ty.normalize({'a': 1}.items())
                {'a': 1}
                >>> ty.normalize((1, 2))
                [1, 2]
                >>> ty.normalize(b'hi')
                'hi'
        """
        return ut.normalize(data)

    @overload
    @classmethod
    def read_scalars[S: Scalar](cls, data: String, tvar: type[S] | MyType[S]) -> list[S]: ...
    @overload
    @classmethod
    def read_scalars(cls, data: String) -> list[Scalar]: ...
    @classmethod
    def read_scalars[S: Scalar](
        cls,
        data: String,
        tvar: type[S] | MyType[S] = Scalar,  # ty:ignore[invalid-parameter-default]
    ) -> list[S]:
        """Attempt to read scalar values out of a string using regex patterns.

        Note that a `bool` target currently yields the raw regex matches (truthy for matched
        true-forms, None otherwise) rather than proper booleans.

        Args:
            data: The source data to read from.
            tvar: The scalar type to seek out.
        Returns:
            A list of the scalar values found, empty when nothing matches.
        Examples:
            Extract every int embedded in a sentence::

                >>> from my import ty
                >>> ty.read_scalars('I have 3 cats and 12 dogs', int)
                [3, 12]
        """
        if not data:
            return []
        target: MyType[S] = MyType.new(tvar)
        text = tyt.normalize(data)
        targets: tuple[type[Scalar], ...] = tuple(filter(target.match, Scalars))

        counts = {
            _name: _val
            for t in targets
            if ((_name := t.__name__) and (_val := cls.RGXS[_name].findall(text)))
        }
        if not counts:
            return []

        def _calc(item: tuple[str, list[str]]) -> int:
            """Sort potential target types by their coverage of the string."""
            _, matches = item
            return int((len(text) - sum(map(len, matches))) / len(text))

        name, matches = min(counts.items(), key=_calc)
        if name == 'bool':
            return [cls.RGXS['bool_true'].fullmatch(m) is not None for m in matches]

        return [v for m in matches if (v := cls.cast(m, target)) is not None]


tyt = typecast = TypeCast
register = TypeCast.register


class CastFlags(pyd.BaseModel):
    """Frozen, hashable snapshot of the cast chamber's four leniency flags.

    Mirrors `Typist`'s `firsts`/`atomics`/`splits`/`wraps` fields, but as a value object that
    is resolved *once* per public `cast()` entry point and threaded through the `Transform`
    recursion, instead of being read live off the mutable global `Typist` singleton mid-cast.
    See `docs/DESIGN-cast-flags.md` for the full rationale.
    """

    model_config = pyd.ConfigDict(frozen=True)

    #: `Vec -> Atom` Collapse a multi-element series to its first element (`[1, 2] -> 1`).
    firsts: bool = True

    #: `Vec -> Atom` Unwrap a single-element series (`[1] -> 1`).
    atomics: bool = True

    #: `String -> Struct` Split a string before casting it to a collection (`'a.b' -> ['a', 'b']`).
    splits: bool = True

    #: `Atom <-> Struct` Wrap an atom into a collection, and vice-versa (`'a' -> ['a']`).
    wraps: bool = True

    @classmethod
    def preset(cls, level: CastPreset = 'basic') -> CastFlags:
        """Build a `CastFlags` bundle for a strictness tier.

        Args:
            level: The strictness tier -- 'strict' disables every loose coercion, 'basic'
                enables the everyday conveniences, and 'flex' additionally wraps atoms into
                collections.
        Returns:
            A `CastFlags` instance for the given tier.
        Examples:
            Bundle a full strictness tier in one call::

                >>> from my import CastFlags
                >>> CastFlags.preset('strict')
                CastFlags(firsts=False, atomics=False, splits=False, wraps=False)
        """
        if level == 'strict':
            return cls(firsts=False, atomics=False, splits=False, wraps=False)
        elif level == 'basic':
            return cls(firsts=True, atomics=True, splits=True, wraps=False)
        elif level == 'flex':
            return cls(firsts=True, atomics=True, splits=True, wraps=True)
        else:
            raise ValueError(f'Invalid preset level: {level}')

    @classmethod
    def resolve(cls, flags: CastFlags | CastPreset | None) -> CastFlags:
        """Resolve a per-call `flags=` argument to a concrete snapshot.

        An explicit `CastFlags` instance or preset-level string wins outright; `None` snapshots
        the live `Typist` singleton's current fields -- the compatibility seam that keeps direct
        `ty.splits = ...` mutation (and friends) working as the process-wide default source,
        while still giving each cast one consistent flag set from start to finish.

        Examples:
            Resolve a preset name, or pass an explicit snapshot through untouched::

                >>> from my import CastFlags
                >>> CastFlags.resolve('basic').wraps
                False
                >>> flags = CastFlags(splits=False)
                >>> CastFlags.resolve(flags) is flags
                True
        """
        if isinstance(flags, CastFlags):
            return flags
        elif isinstance(flags, str):
            return cls.preset(flags)
        ty = _TypingBase._ty()
        return cls(firsts=ty.firsts, atomics=ty.atomics, splits=ty.splits, wraps=ty.wraps)


class Transform[T0, T1]:
    """An ephemeral class that represents a single attempted coercion.

    Deliberately a **plain class -- not a pydantic model.** A `Transform` is constructed on
    every single `cast()` call and never crosses a serialization boundary, so it wants none of
    pydantic's per-construction validation. It previously *fought* that machinery anyway --
    passing plain `MyType` instances to dodge the deep re-validation that recurses forever
    through the self-referential `POS` sentinel. Construction is now just a few attribute
    writes, which is all this object ever needed.
    """

    RGXS: ClassVar[dict[str, re.Pattern]] = TypeCast.RGXS

    t0: MyType
    t1: MyType
    data: T0
    flags: CastFlags

    # -------------------
    # `.` Initial Methods
    # -------------------
    def __init__(
        self,
        data: T0,
        target: AnyType[T1],
        source: AnyType[T0] | None = None,
        flags: CastFlags | None = None,
    ) -> None:
        """Initialize the (highly-ephemeral) casting context.

        Args:
            data: The source data to cast.
            target: The target type to cast to.
            source: An explicit MyType for the source data, if known.
            flags: The resolved cast-flag snapshot for this cast. Callers (`TypeCast.cast`)
                resolve this exactly once at the public entry point; `None` here falls back to
                resolving it fresh (against the live `Typist` singleton), for callers that
                construct a `Transform` directly.
        """
        self._src_type = type(data)
        normalized = tyt.normalize(data)
        self.data = normalized
        self.t0 = MyType.new(source) if source is not None else MyType.typeof(normalized)
        # Inform concretization with the *pre-normalize* `data` -- `normalize` collapses a `set`
        # (and other non-list Vecs) down to a plain `list`, which would otherwise make an
        # abstract target like `Collection[int]` concretize to `list` instead of `set`.
        self.t1 = self.concretize(MyType.new(target), data)
        self.flags = flags if flags is not None else CastFlags.resolve(None)

    @property
    def ty(self) -> Typist:
        """The shared `Typist` facade for match/check/cast (mirrors `_TypingBase.ty`)."""
        return _TypingBase._ty()

    @property
    def _t0(self) -> type[T0]:
        """The concrete source type (`type[T0]`), or raise `Decline` if not a plain class."""
        ret = self.t0.root
        if not isinstance(ret, type):
            # A transform reaching for the concrete source class got a parametrized/non-type form
            # (e.g. `list[str]`, whose `.root` is the generic alias, not a plain class). It cannot
            # proceed -- decline so the loop tries a more general candidate. Latent-bug note: the
            # old blanket `suppress(Exception)` ate the AssertionError this used to raise, so the
            # model transforms (`_model_to_model`, `_model_to_object`) were silently declining
            # every parametrized-container source anyway; this just names that outcome.
            raise Decline(f'no concrete root type for t0: {self.t0}')
        return ret

    @property
    def _t1(self) -> type[T1]:
        """The concrete target type (`type[T1]`), or raise `Decline` if not a plain class."""
        ret = self.t1.root
        if not isinstance(ret, type):
            if not self.t1.origin and isinstance(self.t1.main, type):
                # A MONO special form (e.g. `Annotated[int, ...]`) already resolved its `main`
                # onto the wrapped concrete type during parsing -- only `root` is left holding
                # the stale, un-unwrapped alias. Fall back to the type that's already been
                # unwrapped instead of declining a target that *is* concrete underneath its
                # wrapper. `origin` stays falsy here (unlike a genuine parametrized generic such
                # as `list[str]`, whose `origin` is `list`), so this can't misfire on those.
                return self.t1.main
            # See `_t0`: a parametrized/non-type target has no plain-class root to build from.
            raise Decline(f'no concrete root type for t1: {self.t1}')
        return ret

    def _finalize(self, data: object) -> T1 | None:
        """Finalize a cast result: encode/decode str<->bytes and build the target type."""
        t1 = self.t1
        if data is None or t1 is None:
            # A transform that produced nothing is a non-match -- propagate None so the
            # candidate loop tries the next transform, rather than coercing (e.g. str(None)
            # -> the literal 'None') a failure into a bogus success.
            return None
        elif isinstance(data, str) and bytes in t1:
            data = data.encode()
        elif isinstance(data, bytes) and str in t1:
            data = data.decode()

        # Catch Key/Val mismatches
        t0 = self.t0 if self.data == data else MyType.new(data)
        if t0.keys and t1.keys and t0.keys != t1.keys:
            pass

        # Construct the concrete target type from the (already element-coerced) `data`. NOTE: call
        # `t1.main` -- the underlying type (e.g. `str`, `list`) -- NOT the `MyType` itself, which is
        # not callable. (Bound to a plain `type` local first: narrowing `data` against the
        # `type[T] | type[UnionType] | ...` attribute form confuses the checker below.)
        main: type | None = t1.main
        if main is None:
            return None
        # Constructing the concrete target from already-coerced data. A `TypeError`/`ValueError`
        # here means this data simply isn't valid for that constructor -- a decline (pydantic's
        # `ValidationError` is a `ValueError`, so model construction failures are covered). Any
        # other exception is an unexpected crash and now reaches the dispatch valve.
        with ctx.suppress(TypeError, ValueError):
            if not isinstance(data, main):
                # Re-bind past the `isinstance(data, main)` narrow: the checker models the
                # complement of a `type` variable as `Never`-overlapping, which then makes the
                # runtime-checkable `Iterator` protocol below look unsound to it.
                raw: object = data
                if getattr(main, '_fields', None) and isinstance(raw, (list, tuple, Iterator)):
                    # A NamedTuple rebuild is positional: one argument per declared field. Handing
                    # the whole sequence to the constructor binds it to the FIRST field -- and
                    # when the remaining fields have defaults, `Move([2, 3])` quietly "succeeds"
                    # as `Move(depth=[2, 3], place=0)` instead of declining. A wrong-
                    # arity sequence raises here and declines like any other invalid build.
                    return main(*raw)  # type: ignore[bad-return]
                return main(data)  # type: ignore[bad-return]
            return data  # type: ignore[bad-return]

    @ft.cached_property
    def map_items(self: Transform) -> list[tuple[Any, Any]] | None:
        """An already-typecast list of key:val pairs, or None for any non-mapping type."""
        if tyc.is_model(self.data):
            return ut.map_items(self.to(dict) or {})
        elif tyc.is_map(self.data):
            return ut.map_items(self.data)

    # -------------------
    # `-` Private Methods
    # -------------------
    @classmethod
    def _cast_members(
        cls,
        items: Iterable[tuple[str, Any]] | Mapping[str, Any],
        target: type,
        flags: CastFlags | CastPreset | None = None,
    ) -> dict[str, Any]:
        """Cast a mapping's members to match a target class's field types.

        `AutocastModel` calls this directly as its own public entry point (outside a
        `Transform`), so `flags` is resolved here rather than assumed pre-resolved.

        Accepts either an iterable of key-value pairs or a bare mapping (the latter is
        what `AutocastModel._auto_validate` passes). Mappings are normalised through
        `ut.map_items` so the pair-unpacking in the comprehension below never sees a
        bare key string (which would raise ``too many values to unpack`` for keys
        longer than two characters).

        Args:
            items: Key-value pairs or a mapping to cast.
            target: The target class type with type annotations.
            flags: An explicit `CastFlags` snapshot (or preset-level name) to forward to each
                member's cast; `None` resolves against the live `Typist` singleton. See
                `TypeCast.cast`.
        Returns:
            Dictionary with cast values matching target's field types.
        """
        if isinstance(items, Mapping):
            items = ut.map_items(items)
        resolved = CastFlags.resolve(flags)
        annotations = ut.instance_aliases(target)
        return {key: tyt.cast(val, annotations.get(key, Any), flags=resolved) for key, val in items}

    # ---------------
    # `-1` Transforms
    # ---------------
    @register
    def _stream_to_str[S: Stream, T: str](self: Transform) -> str | None:
        """``113 -> 111`` transform."""
        return b.decode() if (b := self.to(bytes)) else None

    @register
    def _stream_to_bytes[S: Stream, T: bytes](self: Transform) -> bytes | None:
        """``Stream -> bytes`` -- coerce a byte-stream object to raw bytes."""
        ret = self.data
        if isinstance(ret, bytearray):
            return bytes(ret)
        elif isinstance(ret, memoryview):
            return ret.tobytes()
        elif isinstance(ret, IO):
            _v = ret.read()
            return _v if isinstance(_v, bytes) else str(_v).encode()
        else:
            return self.data

    @register
    def _stream_to_string[S: Stream, T: String](self: Transform) -> str | None:
        """``Stream -> String`` -- coerce a byte-stream object to a string."""
        return self.to(str)

    @register
    def _string_to_stream[S: String, T: Stream](self: Transform) -> str | bytes | None:
        """``String -> Stream`` -- coerce a string to a byte-stream object."""
        if issubclass(self._t1, (bytearray, memoryview, BytesIO)):
            return tyt.cast(self.data, bytes, flags=self.flags)
        else:
            return tyt.cast(self.data, str, flags=self.flags)

    @register
    def _string_to_str[S: String, T: str](self: Transform) -> str | None:
        """``String -> str`` -- decode bytes to a plain string if needed."""
        val = self.data
        if isinstance(val, bytes):
            val = val.decode()
        return val

    @register
    def _string_to_bytes[S: String, T: bytes](self: Transform[S, T]) -> bytes | None:
        """``'hi' -> b'hi'`` -- encode a string to bytes.

        `bytes` is in `String` but not `Stream`, so neither `_string_to_stream` nor
        `_stream_to_bytes` covers this edge.
        """
        return text.encode() if (text := self.to(str)) is not None else None

    @register
    def _string_to_scalar[S: String, T: Scalar](self: Transform[S, T]) -> Scalar | None:
        """``String -> Scalar`` -- parse a string into a scalar (int, float, bool)."""
        if (text := self.to(str)) is None:
            return
        elif issubclass(self._t1, bool):
            if self.RGXS['bool'].fullmatch(text):
                return self.RGXS['bool_true'].fullmatch(text) is not None
            # An unrecognized word falls back to plain Python truthiness (`'maybe'` -> True),
            # matching the rest of the language. Do this here rather than declining and letting
            # `_object_to_model` stumble into `bool(text)`: that route only works where
            # `inspect.signature(bool)` succeeds, which is 3.13+ (CPython gave `bool` a text
            # signature). On our 3.12 floor it raises `ValueError`, `invocable` reports
            # not-invocable, and the whole cast returned `None` instead of a bool.
            return bool(text)
        else:
            return self.flex_deserialize(text)

    @register
    def _atom_to_scalar[S: Atom, T: Scalar](self: Transform[S, T]) -> Scalar | None:
        # Strings are handled by the more-specific `_string_to_scalar`; recursing through
        # `by(str)` here (str -> str -> scalar) would loop forever on non-numeric strings.
        """``Atom -> Scalar`` -- coerce a non-string atom to a scalar via string routing."""
        if isinstance(self.data, String):
            return None
        return self.by(str)

    @register
    def _string_to_time[S: String, T: Time](self: Transform[S, T]) -> Time | None:
        # I. Normalize & analyze data
        """``String -> Time`` -- parse a string into a datetime, date, time, or timedelta."""
        data = self.to(str)
        if data is None:
            return None
        elif (ret := tyt.cast(data, float, flags=self.flags)) is not None:
            return tyt.cast(ret, source=float, target=self.t1, flags=self.flags)
        elif self.ty.RGXS['short_iso_date'].match(data):
            data = f'20{data}'

        def _to_timedelta(_t: type[timedelta]) -> timedelta:
            """Parse timedelta components and build the target timedelta type."""
            if matches := list(self.ty.RGXS['timedelta'].finditer(data)):
                return _t(
                    **{
                        key: float(val)
                        for m in matches
                        for key, val in m.groupdict().items()
                        if val
                    }
                )
            return _t()

        # II. Deserialize from iso timestamps (`yyyy-mm-dd` and/or `hh:mm:ss`)
        with ctx.suppress(ValueError):
            return self._type_branch(
                self._t1,
                _datetime=lambda _t: _t.fromisoformat(data).replace(tzinfo=UTC),
                _time=lambda _t: _t.fromisoformat(data).replace(tzinfo=UTC),
                _date=lambda _t: _t.fromisoformat(data),
                _timedelta=_to_timedelta,
            )

        # III. Fall back to an external, flexible library. `parse` raises `ParserError` (a
        # `ValueError` subclass) on any string it can't read as a date -- that is a decline, not a
        # crash: fall through to `return None` so a non-date string moves to the next candidate.
        import dateutil.parser  # deferred: only strings that no cheaper parser reads reach here

        d: datetime | None = None
        try:
            d = dateutil.parser.parse(data)
        except (ValueError, OverflowError):
            return None
        if d:
            d = d.replace(tzinfo=UTC)
            return self._type_branch(
                self._t1,
                _datetime=lambda _t: _t.fromtimestamp(d.timestamp(), tz=UTC),
                _date=lambda _t: _t.fromordinal(d.toordinal()),
                _time=lambda _t: _t.fromisoformat(d.time().isoformat()),
                _timedelta=lambda _t: _t(days=d.day, seconds=d.second, microseconds=d.microsecond),
            )

        return None

    @register
    def _string_to_map[S: String, T: Map](self: Transform[S, T]) -> Map | None:
        """``String -> Map`` -- parse a YAML/JSON string into a mapping."""
        if not (text := self.to(str)):
            return
        if text:
            # `from_yaml` raises `ValueError` (srsly wraps YAML parse errors as `ValueError`) or
            # `TypeError` (its own "not the expected type" guard) when `text` isn't a parseable
            # mapping -- a decline. Anything else is unexpected and reaches the dispatch valve.
            with ctx.suppress(ValueError, TypeError):
                return self.proxy(ut.from_yaml(text, dict))

    @register
    def _string_to_vec[S: String, T: Vec](self: Transform[S, T]) -> Vec | None:
        """``String -> Vec`` -- split a string into a list on common delimiters."""
        if not (text := self.to(str)):
            return

        if self.flags.splits:
            if match := self.RGXS['brackets'].fullmatch(text.strip()):
                # I. Split json/yaml-like flow sequences. A `ValueError`/`TypeError` from
                #    `from_yaml` (unparseable / not a list) means this bracketed text isn't a flow
                #    sequence -- suppress narrowly so the `wraps` fallthrough below still runs, and
                #    any *other* exception surfaces at the dispatch valve instead of being eaten.
                with ctx.suppress(ValueError, TypeError):
                    return ut.from_yaml(match[0], list[str], cast=False)
            elif '\n' in text:
                lines = text.splitlines()
                if self.t1.vals and String not in self.t1.vals:
                    lines = ut.condense(map(str.strip, lines))

            elif not (
                self.t1.vals and tym.is_string_type(self.t1.vals) and self.t1.main is not tuple
            ) and (char := next(filter(text.__contains__, [',', '//', ':', '.']), '')):
                # II. Split on common delimiters in order of preference
                #     e.g. one.oneA:two splits on colons, but one.oneA splits on periods.
                #     But only when the target's value type is not a plain string (and
                #     the target is not a tuple) -- a scalar string value like
                #     'a/b/c.txt' must survive the round-trip intact rather than being
                #     fragmented on its own delimiters.  Tuples are exempt: they
                #     represent structured sequences (paths, key chains) where
                #     delimiter splitting is the desired behaviour.
                parts = list(filter(bool, map(str.strip, text.split(char))))
                return (
                    self.ty.multicast(parts, self.t1.vals, flags=self.flags)
                    if self.t1.vals
                    else parts
                )

        if self.flags.wraps:
            # Coerce the wrapped scalar to the target's element type (`'3' -> [3]` for
            # `list[int]`), rather than leaving the raw string sitting inside a typed container.
            # NOTE: a string-element target (e.g. `list[str]`) round-trips through
            # `self.to(str)` as a NOOP, so the "don't split a scalar string" guarantee above is
            # untouched -- this only fixes up *non*-string element types. A total coercion
            # failure (e.g. `'hello' -> list[int]`) falls through to the more general
            # `_atom_to_vec`, which wraps the same way -- matched here rather than re-guarded, to
            # keep the two siblings' fallback behavior consistent.
            return [self.to(self.t1.vals)] if self.t1.vals else [text]

    @register
    def _scalar_to_string[S: Scalar, T: String](self: Transform) -> str | None:
        """``5 -> '5'`` -- serialize a scalar into its plain string form."""
        return str(self.data)

    @register
    def _scalar_to_scalar[S: Scalar, T: Scalar](self: Transform) -> Scalar | None:
        """``20.0 -> 20`` -- convert between numeric scalar types via the target constructor."""
        with ctx.suppress(TypeError, ValueError):
            return self._t1(self.data)

    @register
    def _scalar_to_time[S: Scalar, T: Time](self: Transform) -> Time | None:
        """``1700000000 -> datetime(...)`` -- treat a scalar as a POSIX timestamp / ordinal."""
        with ctx.suppress(TypeError, ValueError, OverflowError, OSError):
            return self._num_to_time(float(self.data), self._t1)

    @register
    def _time_to_string[S: Time, T: String](self: Transform[S, T]) -> String | None:
        """``Time -> String`` -- serialize a datetime/date/time/timedelta to ISO string."""
        if isinstance(self.data, datetime | time):
            # All times are UTC unless stated otherwise, so the offset is implicit: serialize
            # the bare wall-clock form (`...T10:20:30`, not `...T10:20:30+00:00`).
            return self.data.replace(tzinfo=None).isoformat()
        elif isinstance(self.data, date):
            return self.data.isoformat()
        elif isinstance(self.data, timedelta):
            return str(self.data)

    @register
    def _time_to_scalar[S: Time, T: Scalar](self: Transform[S, T]) -> Time | Scalar | None:
        """``Time -> Scalar`` -- convert a time object to a numeric scalar."""
        d = self.data
        if isinstance(d, datetime):
            return d.timestamp()
        elif isinstance(d, date):
            return d.toordinal()
        elif isinstance(d, time):
            return 60 * ((60 * d.hour) + d.minute) + d.second
        elif isinstance(d, timedelta):
            return d.total_seconds()
        return d

    @register
    def _time_to_struct[S: Time, T: Struct](self: Transform[S, T]) -> object | None:
        """``Time -> Struct`` -- decline: time objects have no struct representation."""
        return None

    @register
    def _datetime_to_time[S: datetime, T: Time](self: Transform[S, T]) -> Time | None:
        """``datetime -> Time`` -- narrow a datetime to a date, time, or timedelta."""
        if issubclass(self._t1, time):
            return self.data.time().replace(tzinfo=UTC)
        elif issubclass(self._t1, date):
            return self.data.date()
        elif issubclass(self._t1, timedelta):
            return tyt.cast(self.data.timestamp(), source=float, target=self._t1, flags=self.flags)
        return self.data

    @register
    def _date_to_time[S: date, T: Time](self: Transform[S, T]) -> Time | None:
        """``date -> Time`` -- promote a date to a datetime or narrow to a time/timedelta."""
        ret = self.data
        if issubclass(self._t1, time):
            return time()
        elif issubclass(self._t1, datetime):
            return datetime.combine(self.data, time(0, 0), tzinfo=UTC)
        elif issubclass(self._t1, timedelta):
            return tyt.cast(self.data.toordinal(), source=int, target=self._t1, flags=self.flags)
        return ret

    @register
    def _time_to_time[S: time, T: Time](self: Transform[S, T]) -> T | None:
        """``time -> Time`` -- attempt to convert a bare time to other Time subtypes."""
        if issubclass(self._t1, datetime):
            pass
        elif issubclass(self._t1, date):
            pass
        elif issubclass(self._t1, time):
            pass

    @register
    def _timedelta_to_time[S: timedelta, T: Time](self: Transform[S, T]) -> T | None:
        """``timedelta -> Time`` -- route a timedelta to the target Time type via int seconds."""
        return self.by(int)

    @register
    def _enum_to_string[S: Enum, T: String](self: Transform[S, T]) -> object | None:
        """``Enum -> String`` -- serialize an enum member to a string (value or name)."""
        if ret := self.ty.try_method(self._t1, 'write', _tvar=str):
            return ret

        name, value = self.data.name, self.data.value
        return value if isinstance(value, str) else name.lower()

    @register
    def _enum_to_scalar[S: Enum, T: Scalar](self: Transform[S, T]) -> T | None:
        """``Enum -> Scalar`` -- extract and cast an enum member's value to a scalar."""
        value = self.data.value
        if value and isinstance(value, (String, Scalar)):
            return tyt.cast(value, self._t1, flags=self.flags)

    @register
    def _enum_to_time[S: Enum, T: Time](self: Transform[S, T]) -> T | None:
        """``Enum -> Time`` -- extract and cast an enum member's value to a Time type."""
        value = self.data.value
        if value and isinstance(value, (String, Scalar)):
            return tyt.cast(value, self._t1, flags=self.flags)

    @register
    def _enum_to_enum[S: Enum, T: Enum](self: Transform[S, T]) -> T | None:
        # I. If the enum has it's own read method, try that on the name and value
        """``Enum -> Enum`` -- map an enum member to the target by name, value, or custom read."""
        name, value = self.data.name, self.data.value
        for val in (name, value):
            if ret := self.ty.try_method(self._t1, 'read', val, _tvar=self._t1):
                return ret

        if name in self._t1.__members__:
            return self._t1[name]
        elif key := ut.find_key(self._t1.__members__, value):
            return self._t1[key]

        if (ret := self._t1.__members__.get(name, None)) is not None:
            return ret
        elif ret := next(
            (m for m in self._t1 if m.value == value),
            None,
        ):
            return ret

    @register
    def _enum_to_vec[S: Enum, T: Vec](self: Transform[S, T]) -> T | None:
        """``Enum -> Vec`` -- decline: enums have no vector representation."""
        return None

    @register
    def _enum_to_map[S: Enum, T: Map](self: Transform[S, T]) -> T | None:
        """``Enum -> Map`` -- decline: enums have no mapping representation."""
        return None

    @register
    def _enum_to_iter[S: Enum, T: Iter](self: Transform[S, T]) -> T | None:
        """``Enum -> Iter`` -- decline: enums have no iterator representation."""
        return None

    @register
    def _enum_to_model[S: Enum, T: Model](self: Transform[S, T]) -> T | None:
        """``Enum -> Model`` -- decline: enums have no model representation."""
        return None

    @register
    def _object_to_enum[S: Object, T: Enum](self: Transform[S, T]) -> T | None:
        """``Object -> Enum`` -- coerce an object to an enum member by value or name."""
        target, data = self._t1, self.data
        # 0. Already a member of the target enum
        if isinstance(data, target):
            return data
        # I. A custom `read` constructor takes precedence
        if (ret := self.ty.try_method(target, 'read', data, _tvar=target)) is not None:
            return ret
        # II. By value (the enum's own lookup, e.g. Color(1) or Status('active'))
        with ctx.suppress(ValueError):
            return target(data)
        # III. By name (exact, then case-insensitive)
        if isinstance(data, str):
            if data in target.__members__:
                return target[data]
            if member := next(
                (m for n, m in target.__members__.items() if n.lower() == data.lower()), None
            ):
                return member
        # IV. By coerced value (e.g. the string '1' -> the int value 1)
        for member in target:
            with ctx.suppress(TypeError, ValueError):
                if member.value == data or type(member.value)(data) == member.value:
                    return member
        return None

    @register
    def _string_to_flag[S: String, T: Flag](self: Transform[S, T]) -> T | None:
        """``String -> Flag`` -- parse a CSV-style string into a combined Flag enum value."""
        if not (text := self.to(str)):
            return
        elif match := self.RGXS['csv'].fullmatch(text.strip()):
            raw_members = match.captures('w')
            if len(raw_members) < 2:
                # A single word (`'READ'`) is one flag member, not a combination -- leave it to the
                # more general `_string_to_enum`. Handling it here would `proxy()` the lone word
                # straight back into this transform (its own csv match is again a single word),
                # recursing until `RecursionError`. That crash used to be swallowed by the dispatch
                # loop's blanket suppress, which then fell through to `_string_to_enum` anyway -- so
                # every single-member flag string paid a full recurse-to-limit-and-unwind before
                # resolving. Declining up front does the same thing, correctly and cheaply.
                return None
            members = ut.condense(map(self.proxy, raw_members))
            if len(members) == len(raw_members):
                _head, *_rest = members
                ret = _head
                for member in _rest:
                    ret |= member
                return ret  # type: ignore[bad-return]

    @register
    def _scalar_to_enum[S: Scalar, T: Enum](self: Transform[S, T]) -> T | None:
        """``Scalar -> Enum`` -- construct an enum member from a scalar value."""
        return self._t1(self.data)

    @register
    def _string_to_enum[S: String, T: Enum](self: Transform[S, T]) -> str | Enum | None:
        """``String -> Enum`` -- resolve a string to an enum member by name or coerced value."""
        if not (text := self.to(str)):
            return
        text = text.strip()
        members = dict(self._t1.__members__)
        if (
            self.t1.vals
            and (val := tyt.cast(text, self.t1.vals, flags=self.flags)) is not None
            and (ret := ut.find_key(members, val))
        ):
            # Get by value
            pass
        elif ret := members.get(text.upper()):
            # Get by name
            pass

        return ret

    @register
    def _atom_to_vec[S: Atom, T: Vec](self: Transform[S, T]) -> list | None:
        """``Atom -> Vec`` -- wrap a single atom into a one-element list."""
        if self.flags.wraps and self.data and self.t1.vals:
            with ctx.suppress(TypeError):
                return [self.to(self.t1.vals)]

    @register
    def _flag_to_vec[S: Flag, T: Vec](self: Transform[S, T]) -> list | None:
        """``Flag -> Vec`` -- expand a Flag enum into a list of active member values."""
        return [self._t0(member.value) for member in self._t0 if member in self.data]

    @register
    def _flag_to_map[S: Flag, T: Map](self: Transform[S, T]) -> dict | None:
        """``Flag -> Map`` -- expand a Flag enum into a mapping of active member names to values."""
        return {member.name: member.value for member in self._t0 if member in self.data}

    @register
    def _atom_to_map[S: Atom, T: Map](self: Transform[S, T]) -> dict | None:
        """``Atom -> Map`` -- decline: atoms have no mapping representation."""
        return None

    @register
    def _atom_to_struct[S: Atom, T: Struct](self: Transform[S, T]) -> list | dict | Model | None:
        """``Atom -> Struct`` -- decline: atoms have no struct representation."""
        return None

    @register
    def _vec_to_flag[S: Vec, T: Flag](self: Transform[S, T]) -> T | None:
        """``Vec -> Flag`` -- combine a list of values into a single Flag enum value."""
        ret = self._t1(0)
        for member in self.data:
            if (_new := tyt.cast(member, self._t1, flags=self.flags)) is not None:
                ret |= _new
        return ret

    @register
    def _vec_to_time[S: Vec, T: Time](self: Transform[S, T]) -> Time | list | None:
        """``Vec -> Time`` -- build a Time object from a numeric sequence (constructor fields)."""
        if not (d := list(self.data)):
            pass
        elif len(d) == 1 and (_vt := self.t0.vals) and tym.is_atom_type(_vt):
            # I. Unwrap monotomic lists
            return self.proxy(d[0])
        elif len(d) >= 3 and all(isinstance(part, int) for part in d):
            # II. A numeric sequence can represent datetime/date/time constructor fields.
            # Wrong arity or out-of-range components decline back to the original list.
            parts = d

            def _to_time(target: type[time]) -> time:
                """Build a `time` from a 3- or 4-element numeric vector (h, m, s[, us])."""
                if len(parts) not in {3, 4}:
                    raise ValueError('time vectors require 3 or 4 components')
                hour, minute, second = parts[:3]
                microsecond = parts[3] if len(parts) == 4 else 0
                return target(hour, minute, second, microsecond, tzinfo=UTC)

            with ctx.suppress(TypeError, ValueError):
                return self._type_branch(
                    self._t1,
                    _datetime=lambda target: target(*parts, tzinfo=UTC),
                    _date=lambda target: target(*parts),
                    _time=_to_time,
                )
        return d

    @register
    def _vec_to_string[S: Vec, T: String](self: Transform[S, T]) -> str | None:
        """``[] -> '[]'`` -- serialize a sequence into its plain string form."""
        if issubclass(self._src_type, (set, frozenset)):
            # `normalize` collapses sets to plain lists (see `__init__`), which would otherwise
            # lose the `set()`/`frozenset(...)` repr in favor of a `[]`-style one.
            return str(self._src_type(self.data))
        return str(self.data)

    @register
    def _vec_to_atom[S: Vec, T: Atom](self: Transform[S, T]) -> T | None:
        """``Vec -> Atom`` -- collapse a series to its first element or unwrap a singleton."""
        if not self.data:
            return None
        # A multi-element series needs `firsts`; a single-element one needs `atomics`.
        multi = len(self.data) > 1
        if (multi and not self.flags.firsts) or (not multi and not self.flags.atomics):
            return None
        return self.proxy(mi.first(self.data))

    @register
    def _vec_to_vec[S: Vec, T: Vec](self: Transform[S, T]) -> list | None:
        """``Vec -> Vec`` -- re-cast a list with different element types via multicast."""
        data = self.to(list)
        if data is not None and self.t1.vals and self.t0.vals != self.t1.vals:
            # Element types differ -> coerce each element, don't cast the whole list.
            return self.ty.multicast(data, self.t1.vals, flags=self.flags)
        return data

    @register
    def _vec_to_map[S: Vec, T: Map](self: Transform[S, T]) -> T | None:
        """``Vec -> Map`` -- convert a list of key-value pairs into a mapping."""
        data = self.data
        if self.ty.is_map_type(self.t1) and data:
            # I. A list of 2-element pairs -> map items. `normalize` listifies tuples, so
            #    `is_map` (which wants tuple pairs) misses these -- detect them structurally.
            #    Re-cast as a dict so the map->map path coerces keys/values to the target types.
            #    Gated on `is_map_type(t1)` -- a `Model` also iterates to pairs (pydantic's
            #    dict-like `__iter__`) but isn't itself map-shaped; without the gate, recasting
            #    a model instance recurses through `_object_to_model` -> `try_method('new', ...)`
            #    -> `normalize` -> pairs -> here, forever.
            pairs = [
                type_cast('tuple[Any, Any]', tuple(pair))
                for pair in data
                if not isinstance(pair, String) and tyc.is_vec(pair) and len(pair) == 2
            ]
            if len(pairs) == len(data):
                return self.proxy(dict(pairs))

        main = self.t1.main
        if main is not None and issubclass(main, Counter):
            # II. Cast counters, the only map type that takes an iter of single items: coerce
            #     each item to the key type (e.g. 'a.b.c' -> ('a', 'b', 'c')), then count.
            if (kt := self.t1.keys) and kt.main:
                return type_cast('T', Counter(self.ty.multicast(self.data, kt, flags=self.flags)))
            return type_cast('T', Counter(self.data))

    @register
    def _vec_to_iter[S: Vec, T: Iter](self: Transform[S, T]) -> Iterator | AsyncIterator | None:
        # A `Mapping` is itself structurally `Iterable`, so a `Map` target (e.g. dict[str,
        # list[str]]) falls within this transform's bound too. Left unguarded, `_finalize` would
        # blindly do `dict(iter(self.data))` on the resulting iterator -- which for e.g.
        # `['AB', 'CD']` silently "succeeds" via Python's 2-char-string dict gotcha (`{'A':
        # 'B', 'C': 'D'}`) instead of leaving map-shaped targets to the map transforms.
        """``Vec -> Iter`` -- wrap a sequence as an iterator (sync or async)."""
        if tym.is_map_type(self.t1):
            return None
        elif isinstance(self.data, AsyncIterable):

            async def _gen() -> AsyncGenerator:
                """Async generator yielding items from the source async iterable."""
                async for item in self.data:
                    yield item

            return _gen()
        else:
            return iter(self.data)

    @register
    def _vec_to_model[S: Vec, T: Model](self: Transform[S, T]) -> T | None:
        """``Vec -> Model`` -- route a list to model construction via `_object_to_model`."""
        if issubclass(self._t1, pyd.BaseModel):
            return self._object_to_model()
        return None

    @register
    def _map_to_string[S: Map, T: String](self: Transform[S, T]) -> str | None:
        """``{} -> '{}'`` -- serialize a mapping into its plain string form."""
        return str(self.to(dict) if not isinstance(self.data, dict) else self.data)

    @register
    def _map_to_scalar[S: Map, T: Scalar](self: Transform[S, T]) -> Scalar | None:
        """A mapping coerces to a scalar only by its length (e.g. truthiness / count)."""
        with ctx.suppress(TypeError, ValueError):
            return self._t1(len(self.to(dict) or {}))

    @register
    def _map_to_time[S: Map, T: Time](self: Transform[S, T]) -> Time | None:
        """Build a Time object from a mapping of its components (e.g. ``{'year': 2026, ...}``)."""
        if not (items := self.map_items):
            return None
        with ctx.suppress(TypeError, ValueError):
            return self._t1(**dict(items))

    @register
    def _map_to_enum[S: Map, T: Enum](self: Transform[S, T]) -> T | None:
        """``Map -> Enum`` -- decline: mappings have no direct enum representation."""
        return None

    @register
    def _map_to_vec[S: Map, T: Vec](self: Transform[S, T]) -> list | T | None:
        """``Map -> Vec`` -- extract values, keys, or stringified pairs from a mapping."""
        v0, v1 = self.t0.vals, self.t1.vals
        if not self.map_items or not v1:
            # I. Without guidance, skip casting altogether
            return self.map_items
        elif tym.is_string_type(v1):
            return [f'{k}: {v}' for k, v in self.map_items]
        elif tym.is_map_type(v1) and self.flags.wraps:
            # II. Wrap objects in lists
            return [self.map_items]
        elif tym.is_map_item_type(v1):
            # III. Cast items as tuples of (key, value) pairs
            return self.proxy(self.map_items)
        elif tym.is_atom_type(v1):
            # IV. Just take values or keys if either matches -- neither matching means this map's
            #     values/keys have no sensible atomic representation, so decline rather than
            #     falling through to `proxy()` and producing a garbage all-`None` cast.
            if tym.match(v0, v1):
                return [v for _, v in self.map_items]
            elif tym.match(self.t0.keys, self.t1.vals):
                return [k for k, _ in self.map_items]
            return None

        return self.proxy(self.map_items)

    @register
    def _map_to_map[S: Map, T: Map](self: Transform[S, T]) -> T | None:
        """``Map -> Map`` -- re-cast a mapping with different key/value types."""
        if not tym.is_map_type(self.t1) or self.t1.main is None:
            # A model target (e.g. a pydantic `BaseModel` subclass like `MatchData`) matches the
            # broad `Map` bound but is not a mapping constructor: the closing `cls(data)` would be
            # `Model(dict)`, which pydantic rejects (`TypeError: takes 1 positional argument`).
            # Leave genuine models to `_object_to_model`. (Formerly this crash was swallowed by the
            # dispatch loop's blanket suppress, which then fell through to that transform anyway.)
            return None
        if not (items := ut.map_items(self.data)):
            return None if items is None else type_cast('T', dict())

        keys, values = map(list, mi.unzip(items))
        # Coerce against the *full* key/value MyType (not `.rtype`, which flattens a nested
        # container type like `dict[str, int]` down to its first arg) so nested maps recurse.
        if self.t1.keys:
            keys = self.ty.multicast(keys, self.t1.keys, flags=self.flags)
        if self.t1.vals:
            values = self.ty.multicast(values, self.t1.vals, flags=self.flags)
        data = dict(zip(keys, values, strict=True))

        # Construct the target mapping, handling a couple of special constructors. Use the
        # concrete origin (`.main`, e.g. `dict`), not `._t1` -- a parametrized target like
        # `dict[str, int]` has a generic-alias `root` that isn't a usable constructor/class.
        main = self.t1.main
        if main is None:
            return None
        constructor = type_cast('Callable[..., T]', main)
        if issubclass(main, defaultdict):
            factory = type_cast(
                'Callable[[], Any] | None', self.t1.vals.main if self.t1.vals else None
            )
            return constructor(factory, data)
        elif issubclass(main, ItemsView):
            return type_cast('T', data.items())
        return constructor(data)

    @register
    def _iter_to_vec[S: Iter, T: Vec](self: Transform[S, T]) -> list | None:
        """``Iter -> Vec`` -- materialize an iterator into a concrete list."""
        if isinstance(self.data, (str, bytes)):
            # A string/bytes has its own dedicated `_string_to_vec` transform, gated by the
            # `splits`/`wraps` flags -- don't let this generic iterable fallback explode it
            # into characters when that transform declines to match (mirrors `_iter_to_object`).
            return None
        data: Iterable | AsyncIterable = self.data
        if isinstance(data, AsyncIterable):

            async def _coalesce() -> list:
                """Coalesce a list of candidate values, returning the first non-None entry."""
                _ret = []
                async for item in data:
                    _ret.append(item)  # noqa: PERF401
                return _ret

            import asyncio as aio  # deferred: asyncio is ~8 ms and only async sources need it

            ret = aio.run(_coalesce())
        else:
            ret = list(data)

        if self.t1.vals:
            cast_ret = self.ty.multicast(ret, self.t1.vals, flags=self.flags)
            if ret and all(v is not None and c is None for v, c in zip(ret, cast_ret)):
                # Every element had a real value but failed to cast -- this isn't a partial
                # cast (which legitimately keeps `None` placeholders for already-`None`
                # elements), it's the wrong element type entirely. Decline so the engine can
                # fall through to another candidate (or fail outright) instead of returning an
                # all-`None` list that looks like a successful cast.
                return None
            return cast_ret
        return ret

    @register
    def _iter_to_object[S: Iter, T: object](self: Transform[S, T]) -> T | None:
        """Hailmary fallback that materializes a *lazy* iterator to a list first.

        Restricted to genuine iterators: a str/bytes or an already-concrete sequence is
        also `Iterable`, but re-listing it and re-casting to the same broad target would
        recurse forever (and a string would be exploded into characters).
        """
        if isinstance(self.data, Iterator) and not isinstance(self.data, (str, bytes)):
            return self.by(list)
        return None

    @register
    def _object_to_iter[S: Map, T: Iter](self: Transform[S, T]) -> T | None:
        # A Mapping is itself an Iterable, so this would fire for map->map targets and explode
        # the dict into a list of keys (then loop). Leave map targets to the map transforms.
        """``Object -> Iter`` -- wrap an arbitrary iterable object as a typed iterator."""
        if tym.is_map_type(self.t1):
            return None
        elif tym.is_string_type(self.t1):
            # A `str`/`bytes` target is also structurally `Iterable`, so this would otherwise
            # steal string targets away from `_map_to_string` (e.g. `{}` -> `'[]'` via an
            # intermediate list, instead of `'{}'` via `_map_to_string`).
            return None
        return self.by(list)

    def _model_fields(
        self: Transform, model: type[Model] | None
    ) -> dict[str, FieldInfo] | dict[str, Field] | dict[str, Any]:
        """Return a map of field names to their annotations, if available."""
        if not model:
            pass
        elif issubclass(model, pyd.BaseModel):
            return model.model_fields
        elif pyd.dataclasses.is_pydantic_dataclass(model):
            return model.__pydantic_fields__
        elif is_dataclass(model):
            return model.__dataclass_fields__
        elif is_typeddict(model):
            return model.__annotations__
        return {}

    @register
    def _model_to_map[S: Model, T: Map](self: Transform[S, T]) -> T | dict | None:
        # Only genuine model sources convert here. A loose target like `MutableSet` matches the
        # `Map` bound, so without this guard the dict produced below would `proxy()` straight back
        # into this transform and recurse forever.
        """``Model -> Map`` -- serialize a pydantic model or dataclass to a plain dict."""
        if not tym.is_model_type(self.t0):
            return None

        ret: dict[str, Any]
        if isinstance(self.data, pyd.BaseModel):
            ret = self.data.model_dump()
        elif result := self.ty.try_method(self.data, 'to_dict', _tvar=dict):
            ret = result
        else:
            ret = {
                f: val
                for f in self._model_fields(self._t1)
                if (val := getattr(self.data, f, empty) is not empty)
            }

        return self.proxy(ret)

    @register
    def _model_to_model[S: Model, T: Model](self: Transform[S, T]) -> T | None:
        """``Model -> Model`` -- re-cast one model into another via dict round-trip."""
        f0, f1 = self._model_fields(self._t0), self._model_fields(self._t1)
        if f0 and f1 and (shared := set(f0.keys()) & set(f1.keys())):
            return self.proxy({f: getattr(self.data, f) for f in shared})

    @register
    def _model_to_object[S: Model, T: Object](self: Transform[S, T]) -> T | None:
        """``Model -> Object`` -- convert a model instance to a plain Python object."""
        fields = self._model_fields(self._t0)
        if 'root' in fields:
            return self.proxy(getattr(self.data, 'root'))
        elif fields:
            return self.proxy({f: getattr(self.data, f) for f in fields})

    @register
    def _object_to_model[S: Any, T: Model](self: Transform[S, T]) -> T | None:
        """Cast data to a class instance using various instantiation strategies.

        Returns:
            Class instance if successful, None otherwise.
        """
        # I. First, try to use the semi-standard `new()` method if available
        if (ret := self.ty.try_method(self._t1, 'new', self.data, _tvar=self._t1)) is not None:
            return ret
        elif tyc.is_map(self.data):
            kwargs = self._cast_members(ut.map_items(self.data), self._t1, self.flags)
            return self.ty.invoke(self._t1, **kwargs)
        else:
            return self.ty.invoke(self._t1, self.data)

    @register
    def _func_to_str[S: Func, T: str](self: Transform[S, str]) -> str | None:
        """``Func -> String`` -- serialize a callable to its string representation."""
        return self.data.__name__ if self.data else None

    @register
    def _func_to_atom[S: Func, T: Atom](self: Transform[S, T]) -> T | None:
        """``Func -> Atom`` -- convert a callable to an atomic value (length or None)."""
        args, rets = tyc.describe_func(self.data)
        if len(rets) == 1 and len(args) == 0 and tym.is_atom_type(rets[0]):
            return self.proxy(self.data())

    # ----------------------------------
    # `-2` Non-registered helper methods
    # ----------------------------------
    @classmethod
    def _derive_container(cls, old: MyType, new_origin: type) -> MyType:
        """Create a new container type based on an existing one with a different origin.

        Args:
            old: The original MyType to derive from.
            new_origin: The new origin type to use.
        Returns:
            New MyType with the new origin but preserving args from old.
        """
        if old.origin and old.args:
            new_args = (arg.root for arg in old.args)
            new_src = new_origin[*new_args]  # type: ignore
        else:
            new_src = new_origin

        return MyType.parse(new_src)

    # -------------------
    # `+` Primary Methods
    # -------------------
    def to_union(self) -> T1 | None:
        """Cast data to a union (split) target.

        Returns the data unchanged if it already satisfies any member of the union (a NOOP,
        e.g. a str passed to `int | str`); otherwise coerces it to a best-fit member: members
        are ranked by `Typist.sort_options` fitness, with score ties broken by declaration
        order (earlier members preferred -- for constraint/bound unions from TypeVars the
        first-listed member is the canonical choice, and hailmary coercions like `bool(...)`
        truthiness must not beat an exact numeric parse just because `bool` was listed last).
        Casting to the NoneType member naturally yields None and is skipped over.

        Returns:
            The (possibly coerced) data, or None if no member could be satisfied.
        Examples:
            Satisfied targets are a NOOP; otherwise members are tried best-fit-first::

                >>> from my import ty
                >>> ty.cast('5', int | str)
                '5'
                >>> ty.cast('5', float | int)
                5
        """
        if self.t1.check(self.data):
            return self.data
        for arg in self.ty.sort_options(self.data, *self.t1.args):
            if (ret := tyt.cast(self.data, arg, flags=self.flags)) is not None:
                return ret
        return None

    def to_literal(self) -> T1 | None:
        """Cast data to a literal type or literal tuple.

        Fails silently if the passed data is a sequence that differs in length from the target
        type's expectations.

        Returns:
            Cast data if it matches the literal, None otherwise.
        """
        data = self.data
        origin: type[T1] | None = self.t1.origin
        if not self.t1.literal_members or origin is None or data is None:
            return

        ret: Any | None = None
        if origin is Literal:
            # I. Cast Literals
            if any(vals.check(data) for vals in self.t1.args):
                ret = data
            else:
                ret = next(
                    (
                        ret
                        for vals in self.t1.args
                        if (ret := tyt.cast(data, vals, flags=self.flags)) is not None
                        and tyc.check(ret, self.t1)
                    ),
                    None,
                )

        elif isinstance(origin, type) and issubclass(origin, tuple):
            # II. Cast literally-positioned tuples
            data = tyt.cast(data, list, flags=self.flags)
            if data is None or len(data) != len(self.t1.args):
                return
            _cast_fn = ft.partial(tyt.cast, flags=self.flags)
            cast_values = tuple(it.starmap(_cast_fn, zip(data, self.t1.args, strict=True)))
            ret = origin(cast_values)

        else:
            raise TypeError(f'Unsupported literal origin: {origin}')

        # III. Validate and return
        if ret is not None and tyc.check(ret, self.t1):
            return ret

    @classmethod
    def flex_deserialize(cls, text: str) -> Scalar | None:
        """Parse text as whichever scalar type's pattern it matches, or None if none match.

        Examples:
            Give a string its most literal scalar reading::

                >>> from my.typing.cast import Transform
                >>> Transform.flex_deserialize(' 42 ')
                42
                >>> Transform.flex_deserialize('hi') is None
                True
        """
        # Numeric parsers own their whitespace: surrounding pad is insignificant when the
        # output is a number (`Scalars` is int/float/complex/bool -- never `str`), so strip
        # before matching. This is the "parsers handle whitespace" half of the no-strip rule.
        text = text.strip()
        for stype in Scalars:
            name = stype.__name__
            if name in cls.RGXS and cls.RGXS[name].fullmatch(text):
                return stype(text)

    @classmethod
    def _branch[T](
        cls,
        x: object,
        pred: Callable[[object, BranchType], bool],
        *,
        _datetime: Callable[[Any], T] | None = None,
        _time: Callable[[Any], T] | None = None,
        _timedelta: Callable[[Any], T] | None = None,
        _date: Callable[[Any], T] | None = None,
        _str: Callable[[Any], T] | None = None,
        _bytes: Callable[[Any], T] | None = None,
        _int: Callable[[Any], T] | None = None,
        _float: Callable[[Any], T] | None = None,
        _bool: Callable[[Any], T] | None = None,
        _enum: Callable[[Any], T] | None = None,
        _vec: Callable[[Any], T] | None = None,
        _map: Callable[[Any], T] | None = None,
        **kwargs: Callable[[type], T],
    ) -> T | None:
        """Shared dispatch core for `_cast_branch`/`_type_branch`.

        Walks the (type, handler) table in a fixed, order-sensitive sequence and returns the
        first handler whose type matches `x` under `pred` -- `isinstance` for cast-branch callers,
        `issubclass` for type-branch callers. `pred` is the only behavioral difference between the
        two public dispatchers; everything else (table contents, table order, matching loop) was
        byte-for-byte duplicated between them and now lives here once.
        """
        pairs: list[tuple[BranchType, Callable[[Any], T] | None]] = [
            (datetime, _datetime),
            (time, _time),
            (timedelta, _timedelta),
            (date, _date),
            (str, _str),
            (bytes, _bytes),
            (int, _int),
            (float, _float),
            (bool, _bool),
            (Enum, _enum),
            (Vecs, _vec),
            (Maps, _map),
        ]

        for tvar, handler in pairs:
            if handler and pred(x, tvar):
                return handler(x)
        return None

    @classmethod
    def _cast_branch[T](
        cls,
        data: object,
        *,
        _datetime: Callable[[datetime], T] | None = None,
        _time: Callable[[time], T] | None = None,
        _timedelta: Callable[[timedelta], T] | None = None,
        _date: Callable[[date], T] | None = None,
        _str: Callable[[str], T] | None = None,
        _bytes: Callable[[bytes], T] | None = None,
        _int: Callable[[int], T] | None = None,
        _float: Callable[[float], T] | None = None,
        _bool: Callable[[bool], T] | None = None,
        _enum: Callable[[Enum], T] | None = None,
        _vec: Callable[[Vec], T] | None = None,
        _map: Callable[[Map], T] | None = None,
        **kwargs: Callable[[type], T],
    ) -> T | None:
        """Dispatch a cast across candidate target types, returning the first non-None result."""
        return cls._branch(
            data,
            isinstance,
            _datetime=_datetime,
            _time=_time,
            _timedelta=_timedelta,
            _date=_date,
            _str=_str,
            _bytes=_bytes,
            _int=_int,
            _float=_float,
            _bool=_bool,
            _enum=_enum,
            _vec=_vec,
            _map=_map,
            **kwargs,
        )

    @classmethod
    def _type_branch[T](
        cls,
        target: type[T],
        *,
        _datetime: Callable[[type[datetime]], datetime] | None = None,
        _time: Callable[[type[time]], time] | None = None,
        _timedelta: Callable[[type[timedelta]], timedelta] | None = None,
        _date: Callable[[type[date]], date] | None = None,
        _str: Callable[[type[str]], str] | None = None,
        _bytes: Callable[[type[bytes]], bytes] | None = None,
        _int: Callable[[type[int]], int] | None = None,
        _float: Callable[[type[float]], float] | None = None,
        _bool: Callable[[type[bool]], bool] | None = None,
        _enum: Callable[[type[Enum]], Enum] | None = None,
        _vec: Callable[[type[Vec]], Vec] | None = None,
        _map: Callable[[type[Map]], Map] | None = None,
        **kwargs: Callable[[type], T],
    ) -> T | None:
        """Dispatch to a type-specific lambda based on the target Time subtype."""
        return type_cast(
            'T | None',
            cls._branch(
                target,
                lambda value, tvar: isinstance(value, type) and issubclass(value, tvar),
                _datetime=_datetime,
                _time=_time,
                _timedelta=_timedelta,
                _date=_date,
                _str=_str,
                _bytes=_bytes,
                _int=_int,
                _float=_float,
                _bool=_bool,
                _enum=_enum,
                _vec=_vec,
                _map=_map,
                **kwargs,
            ),
        )

    def _num_to_time[T: Time](self, data: int | float, target: type[T]) -> T | None:
        """Convert a number to a Time object treating it as a timestamp or ordinal.

        Args:
            data: The numeric value to convert.
            target: The target Time type (datetime, date, time, or timedelta).
        Returns:
            Converted Time object if successful, None otherwise.
        """
        return self._type_branch(
            target,
            _datetime=lambda t: t.fromtimestamp(data, tz=UTC),
            _date=lambda d: d.fromordinal(int(data)),
            _time=lambda t: t.fromisoformat(
                datetime.fromtimestamp(data, tz=UTC).time().isoformat()
            ).replace(tzinfo=UTC),
            _timedelta=lambda t: t(seconds=float(data)),
        )

    @classmethod
    def concretize(cls, target: MyType, data: object) -> MyType:
        """Convert abstract container types to concrete ones based on data.

        Args:
            target: The target MyType.
            data: The source data to inform concretization.
        Returns:
            The target as-is when already concrete, otherwise a copy with a concrete origin.
        """
        main = target.main
        if main is None:
            return target

        new_main: type | None = None
        if main in ABSTRACT_GENERICS['maps']:
            new_main = type(data) if tyc.is_map(data) else dict
        elif main in ABSTRACT_GENERICS['sets']:
            new_main = set
        elif main in ABSTRACT_GENERICS['vecs']:
            new_main = type(data) if tyc.is_vec(data) else list

        if new_main is not None:
            return cls._derive_container(target, new_main)
        return target

    # ------------------
    # `*` Public Methods
    # ------------------
    @classmethod
    def _try_read_enum[T: Enum](cls, data: object, target: type[T]) -> object | None:
        """Attempt to read an enum member via a custom `read` class method, if present."""
        if read_method := _TypingBase._ty().get_method(target, 'read'):
            if (ret := _TypingBase._ty().invoke(read_method, data)) is not None:
                return ret

    def to[B](self, t1: AnyType[B]) -> B | None:
        """Shorthand for casting our current data to an interim type."""
        return tyt.cast(self.data, source=self.t0, target=t1, flags=self.flags)

    def proxy(self, data: Any) -> T1 | None:
        """Shorthand for casting new data to our target type."""
        return tyt.cast(data, self.t1, flags=self.flags)

    def by(self, *args: AnyType) -> T1 | None:
        """Shorthand casting to the target type through one or more intermediary types.

        Each intermediate is an actual cast *target* in turn (the source of each hop is
        inferred from the running value), so `by(list)` truly materializes a list before
        casting onward -- which also stops hailmary fallbacks from re-selecting themselves.
        """
        cur: Any = self.data
        for t1 in (*args, self._t1):
            cur = tyt.cast(cur, target=t1, flags=self.flags)
            if cur is None:
                break
        return cur

    @staticmethod
    @ft.lru_cache(maxsize=2**11)
    def _dispatch_candidates(
        t0: MyType, t1: MyType, flags: CastFlags
    ) -> tuple[TransformEntry, ...]:
        """Filter and specificity-sort `_TRANSFORMS` for a `(t0, t1, flags)` triple.

        This is the expensive part of every cast -- scanning the full registered-transform
        table and re-sorting it by specificity -- and the result is pure for a fixed registry.
        `TypeCast.register` may extend `_TRANSFORMS` after initial setup, so every successful
        insertion clears this cache before another cast can reuse an obsolete candidate tuple.
        `CastFlags` is frozen/hashable (see `docs/DESIGN-cast-flags.md`). `flags` remains part of
        the key even though no transform's *bound* is flag-dependent today; that keeps a future
        flag-sensitive registration from sharing entries across flag tiers. Returning a `tuple`,
        rather than the `list` the un-memoized code built, prevents callers from mutating cached
        results.

        Specificity is a *partial* order (subset of bounds), so a plain `.sort()` on
        `MyType.__lt__` scrambles it -- e.g. letting `object`-bound hailmary transforms beat
        `_scalar_to_string`.

        Ordering by a `cmp_to_key` comparator does not fix that, because a comparator returning
        `0` for *incomparable* entries (rather than *equal* ones) is intransitive, and `list.sort`
        is only well-defined for a total order. Identical input and an identical comparator
        produced different orders under 3.12 and 3.13 -- Timsort's result depends on its internal
        merge sequence, which is not part of the language contract. That is a latent
        correctness bug on *every* interpreter, not a 3.12 quirk: on 3.12 it demoted
        `_vec_to_string` from first to ninth for a `(list -> str)` cast, so `_map_to_map` won and
        `cast([], str)` returned `'{}'` instead of `'[]'`.

        So rank by a *total* key instead: how many rival candidates each entry is strictly
        narrower than (descending), with the registration index as a deterministic tiebreak --
        `_register_impl` already inserts each entry ahead of anything more general, so that
        index is itself meaningful. This is stable across interpreter versions by construction.

        Args:
            t0: The source MyType.
            t1: The target MyType.
            flags: The resolved cast-flag snapshot for this cast.
        Returns:
            Candidate `(source_bound, target_bound, fn)` entries, most- to least-specific.
        """

        def _within(a: TransformEntry, b: TransformEntry) -> bool:
            """Whether `a`'s bounds are a (non-strict) subset of `b`'s."""
            (a0, a1, _), (b0, b1, _) = a, b
            return (a0 == b0 or a0 in b0) and (a1 == b1 or a1 in b1)

        def _strictly_narrower(a: TransformEntry, b: TransformEntry) -> bool:
            """Check whether one type is strictly narrower than another."""
            return _within(a, b) and not _within(b, a)

        candidates = [(k0, k1, tr) for k0, k1, tr in _TRANSFORMS if t0 in k0 and t1 in k1]
        ranked = sorted(
            enumerate(candidates),
            key=lambda pair: (-sum(_strictly_narrower(pair[1], b) for b in candidates), pair[0]),
        )
        return tuple(entry for _, entry in ranked)

    def __call__(self, new_data: T0 | None = None) -> T1 | None:
        """Main entrypoint for casting a value to a new type."""
        # I. Normalize data
        if new_data:
            self.data = tyt.normalize(new_data)

        # II. Branch immediately for special cases
        if self.t1.literal_members:
            return self.to_literal()
        elif self.t1.is_split:
            return self.to_union()
        elif not self.t1.main or self.data is None:
            return None
        elif self.t1.check(self.data):
            return self.data

        # Get a list of relevant transformations, sorted from most- to least-specific; memoized
        # per `(t0, t1, flags)` -- see `_dispatch_candidates`.
        candidates = self._dispatch_candidates(self.t0, self.t1, self.flags)

        # Try each of the candidates in turn, returning the first successful cast (if any). A
        # transform signals "not my pair" by raising `Decline` (or returning the `None` sentinel,
        # still honored) -- the next (more general) candidate is then tried, rather than aborting
        # the whole cast.
        for *_, tr in candidates:
            try:
                if (ret := self._finalize(tr(self))) is not None:
                    return ret
            except Decline:
                continue
