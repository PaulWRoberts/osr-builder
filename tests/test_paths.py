from aose.paths import PROJECT_ROOT, game_dir


def test_game_dir_points_at_pack():
    assert game_dir("ose") == PROJECT_ROOT / "data" / "ose"
    assert (game_dir("ose") / "classes" / "fighter.yaml").exists()
