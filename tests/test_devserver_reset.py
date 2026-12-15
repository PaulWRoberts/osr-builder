"""``--reset`` wipes the dev state folder even where Windows marks part of it
read-only (OneDrive does this to synced folders, and ``shutil.rmtree`` then
stops with "Access is denied")."""
import os
import stat

from aose.devserver import remove_state_dir


def test_reset_removes_read_only_folders_and_files(tmp_path):
    state = tmp_path / ".devstate"
    drafts = state / "users" / "dev-player" / "drafts"
    drafts.mkdir(parents=True)
    note = drafts / "draft.json"
    note.write_text("{}", encoding="utf-8")
    os.chmod(note, stat.S_IREAD)
    os.chmod(drafts, stat.S_IREAD)

    remove_state_dir(state)

    assert not state.exists()


def test_reset_of_a_missing_folder_does_nothing(tmp_path):
    remove_state_dir(tmp_path / "absent")
    assert not (tmp_path / "absent").exists()
