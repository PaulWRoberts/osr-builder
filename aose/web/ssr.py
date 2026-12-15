"""Optional server-side rendering of Svelte pages through a Node subprocess.

Off by default; production serves the plain shell and the browser renders.
``AOSE_SSR=1`` (set by ``tests/conftest.py``) turns it on so tests that assert
on page HTML see the real Svelte markup for the exact payload the route built.

One long-lived ``node frontend/ssr-server.mjs`` process reads one JSON payload
per line on stdin and answers ``{"head", "body"}`` (or ``{"error"}``) per line.
"""
from __future__ import annotations

import atexit
import json
import os
import re
import shutil
import subprocess
import threading

from aose.paths import PROJECT_ROOT

FRONTEND_DIR = PROJECT_ROOT / "frontend"
SERVER_SCRIPT = FRONTEND_DIR / "ssr-server.mjs"
BUNDLE = FRONTEND_DIR / "dist-ssr" / "ssr.js"


class SsrError(RuntimeError):
    pass


def enabled() -> bool:
    return os.environ.get("AOSE_SSR") == "1"


class _Bridge:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._proc: subprocess.Popen[str] | None = None

    def _ensure(self) -> subprocess.Popen[str]:
        if self._proc is not None and self._proc.poll() is None:
            return self._proc
        if not BUNDLE.exists():
            raise SsrError(f"SSR bundle missing at {BUNDLE}; run `npm --prefix frontend run build`.")
        node = shutil.which("node")
        if node is None:
            raise SsrError("AOSE_SSR=1 needs Node.js on PATH.")
        self._proc = subprocess.Popen(
            [node, str(SERVER_SCRIPT)], cwd=str(FRONTEND_DIR),
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=None,
            text=True, encoding="utf-8", bufsize=1,
        )
        return self._proc

    def render(self, payload: dict) -> tuple[str, str]:
        with self._lock:
            proc = self._ensure()
            assert proc.stdin is not None and proc.stdout is not None
            proc.stdin.write(json.dumps(payload) + "\n")
            proc.stdin.flush()
            line = proc.stdout.readline()
            if not line:
                self._proc = None
                raise SsrError("SSR process exited without answering.")
            result = json.loads(line)
            if "error" in result:
                raise SsrError(result["error"])
            return result["head"], result["body"]

    def close(self) -> None:
        if self._proc is not None and self._proc.poll() is None:
            self._proc.terminate()
        self._proc = None


_bridge = _Bridge()
atexit.register(_bridge.close)


# Svelte's hydration anchors (<!--[-->, <!--]-->, <!---->, <!--[0-->, head
# hashes). The browser mounts fresh rather than hydrating, so test HTML drops
# them and reads like the hand-written markup it replaced.
_ANCHORS = re.compile(r"<!--(?:\[!?-?\d*|\]|[0-9a-z]+)?-->")


def render(payload: dict) -> tuple[str, str]:
    head, body = _bridge.render(payload)
    return _ANCHORS.sub("", head), _ANCHORS.sub("", body)


def bundle_is_stale() -> bool:
    """True when any front-end source is newer than the SSR bundle."""
    if not BUNDLE.exists():
        return True
    built = BUNDLE.stat().st_mtime
    sources = [p for p in (FRONTEND_DIR / "src").rglob("*") if p.is_file()]
    sources += [FRONTEND_DIR / "vite.config.js", FRONTEND_DIR / "package.json"]
    return any(p.stat().st_mtime > built for p in sources if p.exists())
