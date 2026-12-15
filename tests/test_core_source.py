
import pytest
from fastapi.testclient import TestClient

from aose.data.loader import GameData
from aose.web.app import create_app
from aose.paths import game_dir

DATA_DIR = game_dir("ose")


@pytest.fixture(scope="module")
def game_data():
    return GameData.load(DATA_DIR)


@pytest.fixture
def client(tmp_path):
    examples_dir = tmp_path / "examples"
    examples_dir.mkdir()
    app = create_app(
        data_dir=DATA_DIR, characters_dir=tmp_path / "characters",
        drafts_dir=tmp_path / "drafts", examples_dir=examples_dir,
        settings_path=tmp_path / "settings.json",
    )
    return TestClient(app, follow_redirects=False)


def test_single_core_source(game_data):
    core = [s for s in game_data.sources.values() if s.core]
    assert [s.id for s in core] == ["ose_core"]
    assert core[0].name == "Old-School Essentials"


def test_no_content_tagged_with_old_ids(game_data):
    sources = set(game_data.sources)
    for coll in (game_data.classes, game_data.races, game_data.items,
                 game_data.spells, game_data.enchantments):
        for thing in coll.values():
            assert thing.source in sources


def test_core_content_cannot_be_disabled(game_data):
    from aose.models import RuleSet
    from aose.engine.sources import source_enabled
    fighter = game_data.classes["fighter"]
    assert source_enabled(fighter, RuleSet())
    assert source_enabled(fighter, RuleSet(core_content="bx"))


def test_branding(client):
    r = client.get("/")
    assert "OSE Character Builder" in r.text
    assert "AOSE Character Builder" not in r.text
    for url in ("/settings", "/settings?new=1"):
        assert "Advanced Fantasy" not in client.get(url).text


# --- each pack owns its core source -----------------------------------------

def test_ose_profile_names_its_core_source(game_data):
    assert game_data.game.core_source == "ose_core"
    assert game_data.sources[game_data.game.core_source].core


@pytest.fixture(scope="module")
def fixture_pack(tmp_path_factory):
    from tests.twin import FIXTURE_PACK
    return GameData.load(FIXTURE_PACK)


def test_fixture_pack_owns_its_core_source(fixture_pack):
    assert fixture_pack.game.core_source == "fx_core"
    assert [s.id for s in fixture_pack.sources.values() if s.core] == ["fx_core"]


def test_fixture_pack_content_is_stamped_with_its_core(fixture_pack):
    for coll in (fixture_pack.items, fixture_pack.classes, fixture_pack.races):
        assert coll
        for obj in coll.values():
            assert obj.source == "fx_core", obj.id
            assert obj.is_core, obj.id


def test_explicit_source_survives_stamping(tmp_path):
    from tests.twin import FIXTURE_PACK
    import shutil
    pack = tmp_path / "pack"
    shutil.copytree(FIXTURE_PACK, pack)
    classes = next((pack / "classes").glob("*.yaml"))
    classes.write_text(classes.read_text(encoding="utf-8") + "\nsource: ose_core\n", encoding="utf-8")
    (pack / "sources.yaml").write_text(
        (pack / "sources.yaml").read_text(encoding="utf-8")
        + "- id: ose_core\n  name: Other\n  publisher: x\n", encoding="utf-8")
    data = GameData.load(pack)
    cls = data.classes[classes.stem]
    assert cls.source == "ose_core" and not cls.is_core


def test_game_yaml_without_core_source_is_refused(tmp_path):
    from tests.twin import FIXTURE_PACK
    import shutil
    pack = tmp_path / "pack"
    shutil.copytree(FIXTURE_PACK, pack)
    text = (pack / "game.yaml").read_text(encoding="utf-8")
    (pack / "game.yaml").write_text(text.replace("core_source: fx_core\n", ""), encoding="utf-8")
    with pytest.raises(ValueError, match="core_source"):
        GameData.load(pack)


def test_core_source_must_be_a_core_entry_in_sources(tmp_path):
    from tests.twin import FIXTURE_PACK
    import shutil
    pack = tmp_path / "pack"
    shutil.copytree(FIXTURE_PACK, pack)
    text = (pack / "game.yaml").read_text(encoding="utf-8")
    (pack / "game.yaml").write_text(text.replace("fx_core", "fx_missing"), encoding="utf-8")
    with pytest.raises(ValueError, match="core_source"):
        GameData.load(pack)


def test_core_flag_is_never_stored(game_data):
    dumped = game_data.items["sword"].model_dump()
    assert "core_source" not in dumped and "is_core" not in dumped


def test_is_core_follows_a_changed_source(game_data):
    sword = game_data.items["sword"]
    assert sword.is_core
    assert not sword.model_copy(update={"source": "elsewhere"}).is_core
