"""Local access to packaged v1 schemas."""

from importlib.resources import files
from importlib.resources.abc import Traversable


def schema_path(name: str) -> Traversable:
    """Return a resource for a schema name such as 'contracts'."""
    if not name or any(
        character not in "abcdefghijklmnopqrstuvwxyz_0123456789" for character in name
    ):
        raise ValueError("invalid schema name")
    return files(__package__).joinpath("v1", f"{name}.json")
