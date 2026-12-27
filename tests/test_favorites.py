import pandas as pd
import pytest

from rentwise import compare, favorites, paths


@pytest.fixture(autouse=True)
def own_file(tmp_path, monkeypatch):
    monkeypatch.setattr(paths, "FAVORITES_DB", tmp_path / "new" / "favorites.db")


def test_save_and_cancel():
    assert favorites.saved() == {}
    assert favorites.toggle(7, 12000, "套房") is True
    assert favorites.saved()[7]["rent"] == 12000 and not favorites.saved()[7]["compared"]      # 收藏歸收藏，要比較另外按
    assert favorites.toggle(7) is False and favorites.saved() == {}


def test_newest_first_and_only_four_side_by_side():
    for n in range(1, 7):
        favorites.toggle(n)
    for n in range(1, 5):
        assert favorites.toggle_compare(n) is None
    kept = favorites.saved()
    assert list(kept) == [6, 5, 4, 3, 2, 1] and [n for n, x in kept.items() if x["compared"]] == [4, 3, 2, 1]
    assert favorites.toggle_compare(5) == favorites.FULL and not favorites.saved()[5]["compared"]
    assert favorites.toggle_compare(1) is None and favorites.toggle_compare(5) is None
    assert favorites.saved()[5]["compared"] and not favorites.saved()[1]["compared"]


def test_actions_from_the_page():
    df = pd.DataFrame([{"id": 3, "rent": 9000, "title": "雅房"}])
    favorites.act("save:3", df)
    assert favorites.saved()[3]["title"] == "雅房"
    favorites.act("compare:3", df)
    assert favorites.saved()[3]["compared"]
    favorites.act("compare:3", df)
    assert not favorites.saved()[3]["compared"]
    for bad in ("save:99", "save:3;DROP", "delete:3", "", None):
        favorites.act(bad, df)
    assert list(favorites.saved()) == [3]
    favorites.act("save:3", df.iloc[:0])            # 下架了也能取消
    assert favorites.saved() == {}


def test_best_marks_only_a_real_difference():
    assert compare.best([3, 1, None]) == [False, True, False]
    assert compare.best([3, 1], lowest=False) == [True, False]
    assert compare.best([2, 2]) == compare.best([2, None]) == [False, False]
    assert compare.best([1, 1, 2]) == [True, True, False]


def home(**changes):
    base = dict(id=1, city="台北市", district="大安區", kind="雅房", title="雅房", description="", rent=12000, ping=6.0, rent_low=10000, rent_high=14000,
                walk_station="東門", walk_m=400.0, floor_no=3.0, total_floor=5.0, subsidy="可申請租補", roommates="未提供", roommates_text="未提供", after_subsidy=False)
    return {**base, **changes}


def test_table_marks_best_and_lists_silent_items():
    a, b = home(), home(id=2, rent=9000, ping=5.0, walk_m=900.0, subsidy="刊登內容註明不可申請租補", description="不可租補", pets="可養", can_pet=1.0)
    groups, silent = compare.table([a, b], ["無法判斷", "無法判斷"], [[], ["頂樓加蓋"]])
    cells = {name: x for _, lines in groups for name, x in lines}
    assert [x["best"] for x in cells["租金"]] == ["", "最低"] and [x["best"] for x in cells["坪數"]] == ["最大", ""] and [x["best"] for x in cells["捷運"]] == ["最近", ""]
    assert cells["租補"][1]["tone"] == "over" and cells["扣除全額租補後"][1]["text"] == "不適用"
    assert cells["寵物"][0]["text"] is None and "寵物" not in silent and "室友" in silent and "押金" in silent


def test_rent_with_subsidy_taken_off_never_wins():
    a, b = home(), home(id=2, rent=6000, after_subsidy=True)
    groups, _ = compare.table([a, b], ["", ""], [[], []])
    assert [x["best"] for x in dict(groups[0][1])["租金"]] == ["", ""] and "已扣補助" in dict(groups[0][1])["租金"][1]["text"]


def test_rent_from_a_table_is_stored_as_a_plain_number():
    rent = pd.Series([9000]).iloc[0]
    favorites.toggle(8, rent, "雅房")
    assert favorites.saved()[8]["rent"] == 9000 and type(favorites.saved()[8]["rent"]) is int


def test_add_to_compare_saves_first_and_respects_the_limit():
    assert favorites.add_to_compare(9, 8000, "雅房") is None
    assert favorites.saved()[9]["compared"] and favorites.saved()[9]["title"] == "雅房"
    favorites.add_to_compare(9)
    assert not favorites.saved()[9]["compared"]                 # 移出比較，收藏留著
    for n in range(1, 5):
        favorites.add_to_compare(n)
    assert favorites.add_to_compare(9) == favorites.FULL and favorites.add_to_compare(20) == favorites.FULL
    assert 20 not in favorites.saved()                           # 放滿時不會偷偷收藏


def test_export_then_import_on_another_computer(tmp_path, monkeypatch):
    for n in range(1, 4):
        favorites.toggle(n, 9000 + n, f"房{n}")
    text = favorites.export()
    monkeypatch.setattr(paths, "FAVORITES_DB", tmp_path / "other.db")
    favorites.toggle(3, 5000, "本來就有")
    assert favorites.merge(text) == 2 and favorites.merge(text) == 0
    kept = favorites.saved()
    assert set(kept) == {1, 2, 3} and kept[3]["rent"] == 5000 and kept[1]["title"] == "房1"          # 已經有的不蓋掉


def test_import_keeps_the_comparison_limit_and_rejects_other_files():
    import json
    favorites.merge(json.dumps([[n, "2026-12-01", 1, "x", 1] for n in range(1, 9)]))
    assert sum(x["compared"] for x in favorites.saved().values()) == favorites.MOST
    assert all(favorites.merge(x) is None for x in ("", "不是檔案", "{}", '[["1; DROP TABLE favorites"]]'))
