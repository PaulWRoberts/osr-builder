from __future__ import annotations

from pathlib import Path

from aose.web.auth.identity import normalise_email


class Whitelist:
    """Invite list read fresh from a flat file (one email per line).

    Blank lines and ``#`` comments are ignored.  Read per-call so editing the
    file takes effect without a restart.  Missing file admits nobody.

    A lone ``*`` on a line opens sign-up to any Google account that clears
    token verification — the invite gate off, deliberately and visibly, in the
    same file that turns it back on.  Never leave it in a public deployment:
    the whitelist is the only thing standing between a published OAuth consent
    screen and open registration.
    """

    WILDCARD = "*"

    def __init__(self, path: Path) -> None:
        self._path = Path(path)

    def _entries(self) -> set[str]:
        if not self._path.exists():
            return set()
        out: set[str] = set()
        for line in self._path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            out.add(normalise_email(line))
        return out

    def allows(self, email: str) -> bool:
        entries = self._entries()
        return self.WILDCARD in entries or normalise_email(email) in entries
