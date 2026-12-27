import pytest

from rentwise import costs


def home(**changes):
    base = dict(kind="獨立套房", city="台北市", district="大安區", rent=15000, title="套房", description="", rent_includes=None, management_monthly=0.0, electric_fee="臺電繳費",
                electric_per_kwh=None, water_fee="臺水繳費", has_internet=0, has_gas=0, subsidy="未提及租補", deposit="二個月租金", deposit_amount=30000.0,
                service_fee="不收服務費", service_fee_amount=0.0)
    return {**base, **changes}


def line(month, name):
    return next(x for x in month["lines"] if x["name"] == name)


def test_progressive_bill():
    assert costs.bill(0, True) == 0 and costs.bill(120, False) == pytest.approx(213.6)
    assert costs.bill(300, False) == pytest.approx(620.4) and costs.bill(300, True) == pytest.approx(672.6)
    assert costs.bill(330, True) == pytest.approx(749.1)
    assert costs.bill(1100, True) == pytest.approx(213.6 + 535.5 + 646 + 1028 + 1932 + 886)


def test_total_is_the_sum_and_year_mixes_seasons():
    m = costs.monthly(home(), normal=100, summer=250)
    assert m["normal"] == pytest.approx(15000 + 178 + costs.WATER + costs.INTERNET) and m["summer"] > m["normal"]
    assert m["year"] == pytest.approx(m["normal"] * 8 + m["summer"] * 4) == pytest.approx(m["average"] * 12)


@pytest.mark.parametrize("changes,normal,summer", [
    ({"electric_fee": "每度6元"}, 600, 1500), ({"electric_fee": None, "description": "電費一度5.5元"}, 550, 1375), ({"electric_fee": "500元/月"}, 500, 500),
    ({"rent_includes": "電費、水費"}, 0, 0), ({"electric_fee": None, "description": "租金含水電"}, 0, 0)])
def test_electricity_when_written(changes, normal, summer):
    x = line(costs.monthly(home(**changes), 100, 250), "電費")
    assert (x["normal"], x["summer"], x["kind"]) == (pytest.approx(normal), pytest.approx(summer), costs.SURE)


def test_only_air_conditioning_is_extra():
    x = line(costs.monthly(home(electric_fee=None, description="租金含水電\n夏季使用冷氣另外計算電費"), 100, 250), "電費")
    assert x["normal"] == 0 and x["summer"] > 0 and x["kind"] == costs.GUESS


@pytest.mark.parametrize("text", ["不包含電費", "獨立電表一度5.5元(含公共電費)", "租金含水費 電費以台電每度計算", "收垃圾包裹、台水電", "含水電視"])
def test_not_included(text):
    assert costs.included(text) == ""


@pytest.mark.parametrize("value,expected", [("100元/月", (100, False)), ("每人200元/月", (200, True)), ("100/人/月", (100, True)), ("1,500元/月", (1500, False)),
                                            ("臺水繳費", None), ("100元/2個月", None), ("1度20元", None), ("0", None), (None, None)])
def test_fixed_amounts(value, expected):
    assert costs.fixed(value) == expected


def test_unwritten_management_fee_is_listed_not_zero():
    m = costs.monthly(home(management_monthly=None))
    assert m["silent"] == ["管理費"] and all(x["name"] != "管理費" for x in m["lines"])


def test_whole_flat_can_be_split_but_rooms_cannot():
    m = costs.monthly(home(kind="整層住家", rent=30000, management_monthly=1500.0), people=3)
    assert line(m, "租金")["normal"] == 10000 and line(m, "管理費")["normal"] == 500 and line(m, "網路")["normal"] == costs.INTERNET / 3
    assert line(costs.monthly(home(), people=3), "租金")["normal"] == 15000
    assert costs.move_in(home(kind="整層住家", rent=30000, deposit_amount=60000.0), 3)["total"] == 30000


def test_grant_only_when_it_can_be_claimed():
    assert costs.monthly(home(subsidy="可申請租補", description="可租補"))["grant"] == 3600
    assert costs.monthly(home())["grant"] == 0
    assert costs.monthly(home(subsidy="可申請租補", description="可租補", after_subsidy=True))["grant"] == 0


def test_move_in_money():
    assert costs.move_in(home())["total"] == 45000
    guess = costs.move_in(home(deposit="面議", deposit_amount=None, service_fee="收取服務費", service_fee_amount=None))
    assert guess["total"] == 15000 + 30000 + 7500 and [x[3] for x in guess["lines"]] == [costs.SURE, costs.GUESS, costs.GUESS]
    assert costs.move_in(home(service_fee=None, service_fee_amount=None))["silent"] == ["仲介服務費"]


def test_comparison_never_calls_an_incomplete_total_cheapest():
    from rentwise import compare
    homes = [home(rent=9000, management_monthly=None), home(rent=12000), home(rent=15000)]
    groups, _ = compare.table(homes, [None] * 3, [[]] * 3)
    cells = dict(groups[0][1])["每月預估約"]
    assert "未含管理費" in cells[0]["text"] and [c["best"] for c in cells] == ["", "", ""]      # 第一間看起來最低但沒算完，分不出來
    groups, _ = compare.table([home(rent=20000, management_monthly=None), *homes[1:]], [None] * 3, [[]] * 3)
    assert [c["best"] for c in dict(groups[0][1])["每月預估約"]] == ["", "最低", ""]


def test_nav_marks_the_current_page_and_counts_favourites():
    from rentwise import ui
    html = ui.nav(2, "saved", {k: f"?page={k}" for k, *_ in ui.PAGES})
    assert html.count("aria-current") == 1 and 'href="?page=saved" aria-current="page" data-short="收藏" aria-label="我的收藏"><span>我的收藏</span><b>2</b>' in html
    assert "aria-current" not in ui.nav(0, None, {k: "?" for k, *_ in ui.PAGES})


def test_shared_flat_says_the_grant_is_separate():
    from rentwise import compare, ui
    flat = home(kind="整層住家", rent=30000, subsidy="可申請租補", description="可租補")
    month = costs.monthly(flat, people=3)
    assert month["grant"] == 0 and "合租時須個別計算補貼金額" in ui.cost_box(flat, month, costs.move_in(flat, 3))
    groups, _ = compare.table([flat, home()], [None] * 2, [[]] * 2, {"people": 3})
    assert dict(groups[0][1])["扣除全額租補後"][0]["text"] == "需另計"
    assert dict(groups[0][1])["每月預估約"][0]["text"].startswith("每人 ")


@pytest.mark.parametrize("text,water,fee", [("水費 200 元，管理費 1,200 元/月", 200, 1200), ("水費每人每月100元、免管理費", 100, 0), ("水費一度 15 元", costs.WATER, None), ("管理費 80元/坪", costs.WATER, None), ("含管理費", costs.WATER, 0)])
def test_pasted_text_fees_are_read(text, water, fee):
    month = costs.monthly(costs.pasted(text, 9000))
    lines = {x["name"]: x["normal"] for x in month["lines"]}
    assert lines["水費"] == water and lines.get("管理費") == fee and ("管理費" in month["silent"]) == (fee is None)


@pytest.mark.parametrize("text,electric,water", [
    ("台水台電住戶均攤", "台水台電住戶均攤", "台水台電住戶均攤"), ("⚡電費一度5元", "電費一度5元", None), ("2:獨立電錶", "獨立電錶", None), ("🔺水費:100元", None, "水費:100元"),
    ("近捷運台電大樓站", None, None), ("下至水電維修", None, None), ("全室水電重拉", None, None), ("公用電費另計", None, None), ("租金含水電", "租金已含", "租金已含"), ("", None, None)])
def test_reads_bills_from_the_description(text, electric, water):
    assert costs.written({"description": text}) == {k: v for k, v in (("electric_fee", electric), ("water_fee", water)) if v}
    assert costs.written({"description": text, "electric_fee": "依台電", "water_fee": "免"}) == {}


@pytest.mark.parametrize("quote,expected", [("水費每人100元", (100, True)), ("【水費】1人200元", (200, True)), ("【水費】每月 NT$250", (250, False)), ("水費及瓦斯費$200", None),
                                            ("水費管理費$300", None), ("台水台電", None), ("水電費:500元", None), ("", None), (None, None)])
def test_water_amount(quote, expected):
    assert costs.water_amount(quote) == expected


def test_monthly_uses_what_the_owner_wrote():
    month = costs.monthly({"rent": 7000, "kind": "雅房", "description": "台水台電住戶均攤"})
    basis = {x["name"]: x["basis"] for x in month["lines"]}
    assert "台水台電住戶均攤" in basis["電費"] and "未提供" not in basis["電費"]
    assert {x["name"]: x["normal"] for x in costs.monthly({"rent": 7000, "kind": "雅房", "description": "水費每人200元"})["lines"]}["水費"] == 200


def test_commute_laundry_and_water_are_counted_only_when_filled():
    f = home()
    plain, full = costs.monthly(f), costs.monthly(f, days=5, fare=60, wash=4, extra=500, tap=10)
    names = {x["name"]: x for x in full["lines"]}
    assert not {"通勤", "洗衣", "其他費用"} & {x["name"] for x in plain["lines"]}
    assert round(names["通勤"]["normal"]) == 1300 and names["洗衣"]["normal"] == 4 * costs.WASH and names["其他費用"]["normal"] == 500
    assert (names["通勤"]["kind"], names["洗衣"]["kind"]) == (costs.MINE, costs.GUESS)
    guess = costs.monthly({"rent": 7000, "kind": "雅房", "description": ""}, tap=10)
    assert round(line(guess, "水費")["normal"] - costs.WATER, 1) == round(4 * costs.TAP_PRICE, 1)
    fixed = {"rent": 7000, "kind": "雅房", "description": "水費每人200元"}
    assert line(costs.monthly(fixed, tap=20), "水費")["normal"] == 200                # 房東寫了固定金額，用水量不影響


def test_cost_box_says_where_each_amount_comes_from():
    from rentwise import ui
    f = home()
    month = costs.monthly(f, days=5)
    html = ui.cost_box(f, month, costs.move_in(f), 10000)
    assert "conic-gradient" in html and "是刊登寫的" in html and "是你自己填的" in html and "比你的每月住房總預算 10,000 元多" in html
    assert all(f">{x}</b>" in html for x in ("刊登", "估算", "自填"))
    assert "在你的每月住房總預算 99,000 元以內" in ui.cost_box(f, month, costs.move_in(f), 99000) and "你的每月住房總預算" not in ui.cost_box(f, month, costs.move_in(f))
