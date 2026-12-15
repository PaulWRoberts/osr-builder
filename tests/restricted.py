"""A copy of the game data whose OSE pack keeps Carcass Crawler private, so
the tests of the public view's private-source machinery (removal, pinned
rules, refused characters, leak refs) have private content to work on. The
real pack makes every Necrotic Gnome source public."""
from __future__ import annotations

import functools
import shutil
import tempfile
from pathlib import Path

from aose.paths import DATA_ROOT

POLICY = Path(__file__).parent / "fixtures" / "policies" / "ose_without_carcass_crawler.yaml"


@functools.cache
def restricted_data_root() -> Path:
    root = Path(tempfile.mkdtemp(prefix="aose-restricted-")) / "data"
    shutil.copytree(DATA_ROOT, root)
    shutil.copyfile(POLICY, root / "ose" / "public.yaml")
    return root
