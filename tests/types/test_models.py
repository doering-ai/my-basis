############
### HEAD ###
############
### STANDARD
from typing import Any

### EXTERNAL
import pydantic as pyd
import pytest as pyt

### INTERNAL
from my.types.models import ArbitraryModel, ClosedModel, FrozenModel


############
### DATA ###
############
class Handle:
    """A plain class, for which Pydantic builds no schema."""


class FrozenPoint(FrozenModel):
    x: int
    y: int = 0


class ClosedPoint(ClosedModel):
    x: int
    y: int = 0


class StrictPoint(ClosedModel):
    """A subclass that adds a setting: the bases' settings must survive it."""

    model_config = pyd.ConfigDict(strict=True)

    x: int


class ArbitraryJob(ArbitraryModel):
    handle: Handle
    name: str = ''


class FrozenJob(FrozenModel, ArbitraryModel):
    handle: Handle
    name: str = ''


class ClosedJob(ArbitraryModel, ClosedModel):
    handle: Handle
    name: str = ''


############
### BODY ###
############
class TestModels:
    """Test suite for the model bases."""

    # -------------------
    # `+` Primary Methods
    # -------------------
    @pyt.mark.parametrize(
        'model, kwargs, field, frozen',
        [
            (FrozenPoint, dict(x=1), 'x', True),
            (ClosedPoint, dict(x=1), 'x', True),
            (StrictPoint, dict(x=1), 'x', True),
            # Both settings together, in either order of the bases
            (FrozenJob, dict(handle=Handle()), 'name', True),
            (ClosedJob, dict(handle=Handle()), 'name', True),
            # No `frozen`
            (ArbitraryJob, dict(handle=Handle()), 'name', False),
        ],
    )
    def test_assign(
        self, model: type[pyd.BaseModel], kwargs: dict[str, Any], field: str, frozen: bool
    ):
        """Test a field of a frozen model refuses assignment, and any other accepts it."""
        instance = model(**kwargs)
        value = 7 if field == 'x' else 'renamed'
        if frozen:
            with pyt.raises(pyd.ValidationError) as caught:
                setattr(instance, field, value)
            assert caught.value.errors()[0]['type'] == 'frozen_instance'
        else:
            setattr(instance, field, value)
            assert getattr(instance, field) == value

    @pyt.mark.parametrize(
        'model, kwargs, hashable',
        [
            (FrozenPoint, dict(x=1), True),
            (ClosedPoint, dict(x=1, y=2), True),
            (ArbitraryJob, dict(handle=Handle()), False),
        ],
    )
    def test_hash(self, model: type[pyd.BaseModel], kwargs: dict[str, Any], hashable: bool):
        """Test equal frozen instances hash alike, and a mutable one cannot be hashed."""
        if hashable:
            assert hash(model(**kwargs)) == hash(model(**kwargs))
        else:
            with pyt.raises(TypeError):
                hash(model(**kwargs))

    @pyt.mark.parametrize(
        'model, kwargs, error_type',
        [
            # Accepted, and an undeclared field is dropped where nothing forbids it
            (FrozenPoint, dict(x=1), None),
            (FrozenPoint, dict(x=1, z=2), None),
            (ArbitraryJob, dict(handle=Handle(), z=2), None),
            (FrozenJob, dict(handle=Handle(), z=2), None),
            (ClosedPoint, dict(x=1, y=2), None),
            # Forbidden
            (ClosedPoint, dict(x=1, z=2), 'extra_forbidden'),
            (ClosedJob, dict(handle=Handle(), z=2), 'extra_forbidden'),
            # A subclass's own setting joins the bases' settings and replaces none of them
            (StrictPoint, dict(x=1), None),
            (StrictPoint, dict(x='1'), 'int_type'),
            (StrictPoint, dict(x=1, z=2), 'extra_forbidden'),
            # The arbitrary class is checked with `isinstance`
            (ArbitraryJob, dict(handle='text'), 'is_instance_of'),
            (FrozenJob, dict(handle=1), 'is_instance_of'),
        ],
    )
    def test_validate(
        self, model: type[pyd.BaseModel], kwargs: dict[str, Any], error_type: str | None
    ):
        """Test construction accepts, ignores, or rejects each field as the settings say."""
        if error_type is None:
            assert isinstance(model(**kwargs), model)
        else:
            with pyt.raises(pyd.ValidationError) as caught:
                model(**kwargs)
            assert [error['type'] for error in caught.value.errors()] == [error_type]

    def test_validate__needs_arbitrary(self):
        """Test a field of a plain class is an error at class creation without `ArbitraryModel`."""
        with pyt.raises(pyd.PydanticSchemaGenerationError):

            class Plain(FrozenModel):
                handle: Handle
