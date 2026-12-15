# tests/test_state_dir.py
from aose.paths import PROJECT_ROOT, state_dir
from aose.web.app import create_app
from aose.paths import game_dir

DATA_DIR = game_dir("ose")


def test_state_dir_defaults_to_project_root(monkeypatch):
    monkeypatch.delenv("AOSE_STATE_DIR", raising=False)
    assert state_dir() == PROJECT_ROOT


def test_state_dir_honours_env(monkeypatch, tmp_path):
    monkeypatch.setenv("AOSE_STATE_DIR", str(tmp_path))
    assert state_dir() == tmp_path


def test_state_dir_is_read_at_call_time(monkeypatch, tmp_path):
    """Not captured at import — a container sets it before create_app() runs."""
    monkeypatch.setenv("AOSE_STATE_DIR", str(tmp_path / "one"))
    assert state_dir() == tmp_path / "one"
    monkeypatch.setenv("AOSE_STATE_DIR", str(tmp_path / "two"))
    assert state_dir() == tmp_path / "two"


def test_create_app_places_all_state_under_state_dir(monkeypatch, tmp_path):
    monkeypatch.setenv("AOSE_STATE_DIR", str(tmp_path))
    monkeypatch.delenv("AOSE_AUTH", raising=False)
    app = create_app(data_dir=DATA_DIR, seed_from_examples=False)
    assert app.state.characters_dir == tmp_path / "characters"
    assert app.state.drafts_dir == tmp_path / "drafts"
    assert app.state.settings_path == tmp_path / "settings.json"


def test_explicit_arguments_beat_the_env_var(monkeypatch, tmp_path):
    """Tests inject tmp_path directly; that must keep working."""
    monkeypatch.setenv("AOSE_STATE_DIR", str(tmp_path / "ignored"))
    monkeypatch.delenv("AOSE_AUTH", raising=False)
    explicit = tmp_path / "explicit"
    app = create_app(
        data_dir=DATA_DIR,
        characters_dir=explicit / "characters",
        drafts_dir=explicit / "drafts",
        settings_path=explicit / "settings.json",
        seed_from_examples=False,
    )
    assert app.state.characters_dir == explicit / "characters"
    assert app.state.drafts_dir == explicit / "drafts"
    assert app.state.settings_path == explicit / "settings.json"


def test_auth_config_resolves_whitelist_and_users_under_state_dir(monkeypatch, tmp_path):
    monkeypatch.setenv("AOSE_STATE_DIR", str(tmp_path))
    monkeypatch.setenv("AOSE_AUTH", "1")
    monkeypatch.setenv("AOSE_SESSION_SECRET", "sess")
    monkeypatch.setenv("AOSE_FIREBASE_PROJECT_ID", "demo")
    monkeypatch.setenv("AOSE_GAMES", "ose")
    monkeypatch.delenv("FIREBASE_AUTH_EMULATOR_HOST", raising=False)
    app = create_app(data_dir=DATA_DIR, seed_from_examples=False, auth_verifier=object())
    cfg = app.state.auth_config
    assert cfg is not None
    assert cfg.whitelist_path == tmp_path / "whitelist.txt"
    assert cfg.users_root == tmp_path / "users"


def test_hosted_database_stays_at_state_root_with_custom_users_directory(monkeypatch, tmp_path):
    monkeypatch.setenv('AOSE_STATE_DIR', str(tmp_path))
    monkeypatch.setenv('AOSE_AUTH', '1')
    monkeypatch.setenv('AOSE_SESSION_SECRET', 'test-secret')
    monkeypatch.setenv('AOSE_USERS_DIR', 'workspaces/users')
    monkeypatch.setenv('AOSE_GAMES', 'ose')
    app = create_app(data_dir=DATA_DIR, seed_from_examples=False, auth_verifier=object())
    assert app.state.database.path == tmp_path / 'aose.sqlite3'
