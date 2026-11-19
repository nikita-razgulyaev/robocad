"""Command layer. Importing this package registers every command."""

from robocad.commands import (  # noqa: F401
    api,
    decision,
    export,
    feature,
    param,
    project,
    scene,
    session_cmds,
    sketch,
    view,
)
from robocad.commands.base import REGISTRY, execute

__all__ = ["REGISTRY", "execute"]
