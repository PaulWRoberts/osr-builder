"""Where mutable state lives.

Everything the app writes — saved characters, drafts, the global settings file,
per-user workspaces, and the invite whitelist — hangs off one directory, so a
container deployment persists all of it with a single volume mount.

Defaults to the project root, which is exactly the historical layout, so a local
checkout is unaffected. Only stdlib imports here: any module may import this
without risking a cycle.
"""

from __future__ import annotations

import os
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent


def state_dir() -> Path:
    """Root directory for all mutable state, honouring ``AOSE_STATE_DIR``.

    Read at call time rather than at import, so the value is not frozen into
    function default arguments and tests can vary it with ``monkeypatch``.
    """
    configured = os.environ.get("AOSE_STATE_DIR")
    return Path(configured) if configured else PROJECT_ROOT


DATA_ROOT = PROJECT_ROOT / "data"


def game_dir(game_id: str) -> Path:
    """The read-only data pack for one game (``data/<game_id>/``)."""
    return DATA_ROOT / game_id
