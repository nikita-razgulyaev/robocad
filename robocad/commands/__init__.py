"""Command layer. Importing this package registers every command."""

from robocad.commands import (  # noqa: F401
    api,
    decision,
    export,
    feature,
    importer,
    lib,
    ops,
    robot,
    param,
    project,
    reference,
    scene,
    session_cmds,
    timeline,
    sketch,
    view,
)
from robocad.commands.base import REGISTRY, execute

__all__ = ["REGISTRY", "execute"]
