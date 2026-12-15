
import pytest

from aose.data.loader import GameData
from aose.engine.attack_bonus import attack_matrix_row
from aose.models import CharacterSpec, ClassEntry, RuleSet
from aose.sheet.view import build_sheet
from aose.paths import game_dir

DATA_DIR = game_dir("ose")


def test_matrix_row_thac0_19():
    assert attack_matrix_row(19) == [(9, 10), (8, 11), (7, 12), (6, 13), (5, 14), (4, 15), (3, 16),
                                     (2, 17), (1, 18), (0, 19), (-1, 20), (-2, 20), (-3, 20)]


def test_matrix_row_clamps_low():
    row = dict(attack_matrix_row(5))
    assert row[9] == 2 and row[-3] == 8


def test_matrix_matches_book_rows():
    # PB p245 THAC0 17 row, AC -3..9: 20 19 18 17 16 15 14 13 12 11 10 9 8
    assert [r for _, r in reversed(attack_matrix_row(17))] == [20, 19, 18, 17, 16, 15, 14, 13, 12, 11, 10, 9, 8]


@pytest.mark.parametrize("system", ["ascending", "descending_matrix", "descending_thac0"])
def test_sheet_payload_carries_ac_system(system):
    data = GameData.load(DATA_DIR)
    spec = CharacterSpec(
        name="T", abilities={"STR": 10, "INT": 10, "WIS": 10, "DEX": 10, "CON": 10, "CHA": 10},
        race_id="human", classes=[ClassEntry(class_id="fighter", level=1, hp_rolls=[5])],
        alignment="law", ruleset=RuleSet(ac_system=system))
    assert build_sheet(spec, data).ac_system == system


def test_record_sheet_renders_thirteen_column_matrix(tmp_path):
    import re
    from tests.test_sheaf_sheet import _record, _record_client
    rec = _record(_record_client(tmp_path, ac_system="descending_matrix").get("/character/bran").text)
    head = re.search(r'<table class="weap matrix">.*?</thead>', rec, re.S).group(0)
    assert re.findall(r'<th class="acn"[^>]*>(−?\d+)</th>', head) == [
        str(n) if n >= 0 else f"−{-n}" for n in range(9, -4, -1)]
    row = re.search(r'<tr class="w[^"]*"[^>]*>\s*<td class="l">Unarmed.*?</tr>', rec, re.S).group(0)
    cells = [re.sub(r"<[^>]+>", "", c).strip()   # Dmg and Hit hold roll buttons
             for c in re.findall(r'<td class="m[^"]*">(.*?)</td>', row, re.S)]
    # Unarmed +1 on the THAC0 19 row: the +1 comes off each entry (PB p239), so
    # AC -1..-3 (entries 20) need 19.
    assert len(cells) == 2 + 13 and cells[-3:] == ["19", "19", "19"]
    line = re.search(r'data-testid="attack-line">.*?</button>', rec, re.S).group(0)
    assert re.search(r'Matrix row</span>\s*<b class="num">THAC0 19</b>', line)
