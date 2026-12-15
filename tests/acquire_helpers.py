"""Shared test helper: post one acquisition line to a ``/acquire`` endpoint."""
import json
from aose.paths import game_dir


def acquire(client, base_url: str, *, mode: str = "add", extra: dict | None = None, **line):
    """POST ``line`` (AcquisitionLine fields) to ``{base_url}/acquire``.

    ``extra`` carries additional form fields (e.g. a hosted ``revision``)."""
    data = {"line": json.dumps(line), "mode": mode, **(extra or {})}
    return client.post(f"{base_url}/acquire", data=data)


_DATA = None


def acquire_item(client, base_url: str, item_id: str, *, mode: str = "add",
                 extra: dict | None = None, **line):
    """``acquire`` one bundle of catalog item ``item_id`` (its default count)."""
    global _DATA
    if _DATA is None:
        from aose.data.loader import GameData
        _DATA = GameData.load(game_dir("ose"))
    from aose.engine.acquire import default_count
    item = _DATA.items.get(item_id)
    line.setdefault("count", default_count(item) if item is not None else 1)
    return acquire(client, base_url, mode=mode, extra=extra,
                   kind="catalog", catalog_id=item_id, **line)


def _line(item_id: str, data):
    from aose.engine.acquire import default_count
    from aose.models.acquisition import AcquisitionLine
    return AcquisitionLine(kind="catalog", catalog_id=item_id,
                           count=default_count(data.items[item_id]))


def buy_item(spec, item_id: str, data) -> None:
    """Buy one bundle of ``item_id`` onto ``spec`` (spends carried coins)."""
    from aose.engine import acquire
    acquire.buy(spec, _line(item_id, data), data, spec.ruleset)


def add_free_item(spec, item_id: str, data) -> None:
    """Add one bundle of ``item_id`` to ``spec`` without spending gold."""
    from aose.engine import acquire
    acquire.apply(spec, _line(item_id, data), data)
