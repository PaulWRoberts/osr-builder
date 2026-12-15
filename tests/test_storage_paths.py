from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from aose.characters.storage import (
    delete_character,
    load_character,
    safe_character_id,
)
from aose.web.app import create_app
from aose.paths import game_dir

PROJECT_ROOT = Path(__file__).parent.parent
DATA_DIR = game_dir("ose")
EXAMPLES_DIR = PROJECT_ROOT / "examples"


@pytest.mark.parametrize("cid", ["fighter", "grim-the-bold", "a_b-2", "X" * 128])
def test_safe_character_id_accepts_slugs(cid):
    assert safe_character_id(cid) == cid


@pytest.mark.parametrize(
    "cid",
    ["../secrets", "..", "a/b", "a\\b", "", "with space", "X" * 129, "dot.dot"],
)
def test_safe_character_id_rejects_path_tricks(cid):
    with pytest.raises(ValueError):
        safe_character_id(cid)


def test_load_character_rejects_traversal(tmp_path):
    with pytest.raises(ValueError):
        load_character("../../etc/passwd", tmp_path)


def test_delete_character_rejects_traversal(tmp_path):
    victim = tmp_path / "victim.json"
    victim.write_text("{}", encoding="utf-8")
    with pytest.raises(ValueError):
        delete_character("../victim", tmp_path / "sub")
    assert victim.exists()


# ── Integration: the guard survives FastAPI's own path-param decoding ──────
#
# A literal "/" in the URL never reaches the {character_id} route at all —
# Starlette's default single-segment converter fails to match it, producing
# its own generic 404 before our code runs. The traversal payload that
# actually reaches `load_character`/`delete_character` with a hostile value
# is a slash-free token like ".." (sent URL-encoded as %2e%2e so the test
# client doesn't collapse it client-side first). These tests assert the
# response carries our own "Character '..' not found" detail — proving
# `InvalidCharacterId` was caught and mapped to a clean 404, not a 500.

@pytest.fixture(scope="module")
def client():
    app = create_app(data_dir=DATA_DIR, characters_dir=EXAMPLES_DIR)
    return TestClient(app)


def test_route_get_rejects_traversal_id(client):
    response = client.get("/character/%2e%2e", follow_redirects=False)
    assert response.status_code == 404
    assert response.json()["detail"] == "Character '..' not found"


def test_route_delete_rejects_traversal_id(client):
    response = client.post("/character/%2e%2e/delete", follow_redirects=False)
    assert response.status_code == 404
    assert response.json()["detail"] == "Character '..' not found"
