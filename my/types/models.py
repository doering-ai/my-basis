############
### HEAD ###
############
### EXTERNAL
import pydantic as pyd


############
### BODY ###
############
class FrozenModel(pyd.BaseModel):
    """Pydantic model whose instances cannot change after construction.

    Assigning to a field raises, and an instance of a subclass with hashable fields is hashable.
    A subclass that sets its own `model_config` keeps this setting, because Pydantic merges the
    configs of a class and its bases.

    Examples:
        Fields are fixed at construction::

            >>> import pydantic as pyd
            >>> from my import FrozenModel
            >>> class Point(FrozenModel):
            ...     x: int
            ...     y: int
            >>> point = Point(x=1, y=2)
            >>> try:
            ...     point.x = 3
            ... except pyd.ValidationError as error:
            ...     print(error.errors()[0]['type'])
            frozen_instance
            >>> hash(point) == hash(Point(x=1, y=2))
            True
    """

    model_config = pyd.ConfigDict(frozen=True)


class ClosedModel(FrozenModel):
    """Frozen Pydantic model that rejects fields it does not declare.

    A misspelled or retired key fails at construction, where the default would drop it without a
    word.

    Examples:
        An undeclared field raises::

            >>> import pydantic as pyd
            >>> from my import ClosedModel
            >>> class Point(ClosedModel):
            ...     x: int
            >>> try:
            ...     Point(x=1, z=2)
            ... except pyd.ValidationError as error:
            ...     print(error.errors()[0]['type'])
            extra_forbidden
    """

    model_config = pyd.ConfigDict(extra='forbid')


class ArbitraryModel(pyd.BaseModel):
    """Pydantic model whose fields may hold instances of any class.

    Pydantic builds a schema only for the types it knows, and raises on a field of another class
    unless this setting is on. The instance is mutable. For a frozen model with such fields,
    inherit this class and `FrozenModel` (or `ClosedModel`), in either order.

    Examples:
        A field of any class is checked with `isinstance`::

            >>> from my import ArbitraryModel
            >>> class Handle: ...
            >>> class Job(ArbitraryModel):
            ...     handle: Handle
            >>> isinstance(Job(handle=Handle()).handle, Handle)
            True
    """

    model_config = pyd.ConfigDict(arbitrary_types_allowed=True)
