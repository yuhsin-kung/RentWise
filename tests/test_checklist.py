import pytest

from rentwise import risk
from rentwise.checklist import ITEMS, PLACES, build, heater


def keys(fields=None, report=None):
    return {i["key"] for g in build(fields, report) for i in g["items"]}


def test_general_list_follows_the_visit_order():
    places = [g["place"] for g in build()]
    assert places == PLACES[1:]                      # 沒有避雷分析就沒有「這間要特別注意」
    assert {"drain", "locks", "exits", "photos"} <= keys()


def test_items_are_well_formed():
    assert len({x.key for x in ITEMS}) == len(ITEMS)
    assert {x.place for x in ITEMS} == set(PLACES[1:])
    assert not [x.key for x in ITEMS if "？" in x.text or "問房東" in x.text]
    known = {r[0] for r in risk.RULES} | {"window", "partition", "deposit", "lease", "long_lease", "pet_conflict", "too_cheap"}
    assert {c for x in ITEMS for c in x.covered} <= known    # 打錯代號會讓去重失效


@pytest.mark.parametrize("fields,shown,hidden", [
    ({"kind": "雅房"}, {"shared_bath", "shared_kitchen", "housemates"}, set()),
    ({"kind": "雅房", "can_cook": 0}, {"shared_bath"}, {"shared_kitchen"}),
    ({"kind": "整層住家"}, {"drain"}, {"shared_bath", "shared_kitchen", "shared_fridge", "housemates"}),
    ({"floor_no": 1, "total_floor": 5}, {"ground_smell"}, {"top_floor_heat"}),
    ({"floor_no": 5, "total_floor": 5}, {"top_floor_heat"}, {"ground_smell"}),
    ({"floor_no": float("nan")}, {"drain"}, {"ground_smell", "top_floor_heat"}),
    ({"can_pet": 1}, {"pet_terms"}, set()), ({"can_pet": 0}, set(), {"pet_terms"}),
    ({"description": "垃圾代收"}, set(), {"garbage"}), ({"description": "近公園"}, {"garbage"}, set())])
def test_adjusts_to_the_home(fields, shown, hidden):
    found = keys(fields)
    assert shown <= found and not hidden & found


@pytest.mark.parametrize("text,expected", [
    ("附電熱水器", "電"), ("瓦斯熱水器", "瓦斯"), ("有熱水器", None), ("天然瓦斯", None), ("瓦斯熱水器或電熱水器", None), (None, None)])
def test_heater(text, expected):
    f = {"description": text}
    assert heater(f) == expected
    assert len({"heater_gas", "heater_electric", "heater_unknown"} & keys(f)) == 1


def test_report_tips_come_first_without_repeats():
    f = {"kind": "雅房", "description": "木板隔間，無對外窗，共用衛浴"}
    report = risk.analyze(f["description"], "", f)
    first = build(f, report)[0]
    assert first["place"] == PLACES[0] and [i["text"] for i in first["items"]] == report.tips
    assert not {"sound", "window", "shared_bath"} & keys(f, report)


def test_general_item_stays_when_the_tip_was_cut():
    f = {"description": "木板隔間"}
    report = risk.analyze(f["description"], "", f)
    report.tips = []                                 # 超過數量上限而沒列出
    assert "sound" in keys(f, report)


def test_tick_keys_do_not_depend_on_order():
    report = risk.analyze("木板隔間，無對外窗")
    before = {i["text"]: i["key"] for i in build({}, report)[0]["items"]}
    report.tips = report.tips[::-1]
    assert before == {i["text"]: i["key"] for i in build({}, report)[0]["items"]}


def test_does_not_change_the_score():
    report = risk.analyze("無對外窗")
    score = report.score
    build({}, report)
    assert report.score == score


def test_chasing_the_truck_keeps_the_garbage_reminder():
    assert "garbage" in keys({"description": "【垃圾代收費】需自行追垃圾車"})
    assert "garbage" not in keys({"description": "垃圾代收"})
