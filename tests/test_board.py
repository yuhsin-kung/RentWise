"""比較頁：結論、並排的表格、雷達圖的兩項新分數。"""

import pytest

from rentwise import advise, board, compare, costs, predict, ui


def home(n=1, **changes):
    base = dict(id=n, city="台北市", district="大安區", kind="獨立套房", title=f"房{n}", description="", rent=12000, ping=6.0, rent_low=10000.0, rent_high=14000.0, predicted_rent=12000.0,
                walk_station="東門", walk_m=400.0, floor_no=3.0, total_floor=5.0, subsidy="可申請租補", roommates="未提供", roommates_text="未提供", after_subsidy=False,
                management_monthly=0, has_internet=1, social_housing=None, only_for=None)
    return {**base, **changes}


def built(*homes):
    ranked = advise.rank(list(homes), advise.WEIGHTS, 15000)
    homes = [x["home"] for x in ranked]
    months, short, ratings = [costs.monthly(f) for f in homes], board.names(homes), [""] * len(homes)
    groups, silent = compare.table(homes, ratings, [x["warnings"] for x in ranked])
    return ranked, short, months, board.table(ranked, short, months, groups, silent, ratings, {}, {})


def test_names_stay_apart():
    a = home(1)
    assert board.names([a, home(2, walk_station="萬隆站")]) == ["東門站", "萬隆站"]
    assert board.names([a, home(2, ping=9.0), home(3, walk_station=None)]) == ["東門站 6 坪", "東門站 9 坪", "大安區"]
    assert board.names([a, home(2, rent=9000)]) == ["東門站 6 坪 12,000 元", "東門站 6 坪 9,000 元"]


@pytest.mark.parametrize("changes,expected", [({}, 62), (dict(can_cook=1, can_pet=1, has_window=1), 100), (dict(can_cook=0, can_pet=0, has_window=0, only_for="限女性"), 0)])
def test_life_score(changes, expected):
    assert board.life_score(home(**changes)) == expected


@pytest.mark.parametrize("rent,expected", [(9000, 100), (10000, 100), (12000, 70), (14000, 40), (16100, 20), (18200, 0), (30000, 0)])
def test_fair_score(rent, expected):
    assert board.fair_score(home(rent=rent), "") == expected


def test_fair_score_when_it_cannot_be_compared():
    assert board.fair_score(home(), predict.SOCIAL) == board.fair_score(home(after_subsidy=True), "") == board.fair_score(home(rent_low=None), "") == 50


def test_headline_only_claims_what_is_best():
    far = home(2, rent=14500, ping=9.0, walk_station="萬隆", walk_m=900.0)
    ranked, short, months, _ = built(home(1), far)
    title, why = board.headline(ranked, short, months)
    assert title == "東門站綜合排名第一" and "離捷運站最近" in why and "相較於萬隆站，每年可節省 30,000 元" in why and "空間最大" not in why
    title, why = board.headline(*built(home(1, rent=50000), far | {"rent": 60000})[:3])
    assert "遠超出預算" in title
    _, why = board.headline(*built(home(1, management_monthly=None), far)[:3])
    assert "每年" not in why                       # 有費用沒寫，不能說省多少
    _, why = board.headline(*built(home(1), home(2, walk_station="萬隆"))[:3])
    assert "分數相近" in why


def test_over_budget_homes_are_never_called_the_best_match():
    small = home(1, rent=15500, ping=2.0, walk_m=2400.0, walk_station="玫瑰中國城", subsidy=None)
    large = home(2, rent=21000, ping=12.0, walk_m=80.0, walk_station="迴龍", has_washer=1, has_aircon=1)
    ranked, short, months, html = built(small, large)
    assert [x["home"]["id"] for x in ranked] == [1, 2] and ranked[0]["total"] < ranked[1]["total"]       # 排名規則不變
    title, why = board.headline(ranked, short, months)
    assert title == "兩間都超出預算，玫瑰中國城站超出較少" and "最高" not in why
    assert html.count("），排在後面") == 1 and html.index("迴龍站") < html.index("大幅超出預算")
    ranked, short, months, html = built(small, home(3, rent=9000), large)
    assert "綜合排名第一" in board.headline(ranked, short, months)[0]                                            # 有預算內的就照常
    same = built(small, home(4, rent=15500, walk_station="萬隆", subsidy=None))
    assert board.headline(*same[:3])[0] == "兩間都超出預算" and "排在後面" not in same[3]


def test_hidden_cost_is_pointed_out():
    cheap = home(1, rent=11000, electric_fee="每度6元", management_monthly=1500)
    ranked, short, months, _ = built(cheap, home(2, rent=12500, walk_station="萬隆", rent_includes="電費、水費"))
    assert "東門站的租金比萬隆站便宜 1,500 元，但加上水電和管理費，每月反而多約" in board.hidden_cost(ranked, short, months)
    assert board.hidden_cost(*built(home(1), home(2, rent=15000))[:3]) == ""


def test_board_shows_the_important_rows_first_and_nothing_twice():
    *_, html = built(home(1, pets="<b>"), home(2, rent=9000, ping=9.0, walk_station="萬隆", subsidy="刊登內容註明不可申請租補", only_for="限男性"))
    for text in ("每月實際花費", "領到租補後", "與行情比較", "到捷運站", "空間", "要注意的事", "六項評分", "限男性", "僅顯示差異"):
        assert text in html
    assert html.index("每月實際花費") < html.index("領到租補後") < html.index("與行情比較") < html.index("其他條件")
    more = html[html.index("其他條件"):html.index("六項評分")]
    assert "每月預估約" not in more and "坪數" not in more and ">捷運<" not in more and "一年總花費" in more
    assert html.count('role="columnheader"') == 2 and html.count('class="radar"') == 2 and "None" not in html and "nan" not in html


def test_missing_data_does_not_break_the_board():
    *_, html = built(home(1, ping=None, walk_m=None, walk_station=None, predicted_rent=None, rent_low=None, rent_high=None, subsidy=None), home(2, after_subsidy=True, social_housing="社會住宅"),
                     home(3, kind="雅房"), home(4, kind="整層住家", rent=30000))
    assert "無法估算" in html and "無法比較" in html and "開價已扣掉補助" in html and "--n:4" in html and "None" not in html


def test_ai_letters_become_names():
    assert ui.place_codes("A 比房源 B 好", ["東門站", "<b>"]) == "東門站比&lt;b&gt;好" and ui.place_codes("A 好") == "第 1 名好"
    ranked, short, months, _ = built(home(1), home(2, walk_station="萬隆"))
    said = {"opening": "A 最好<script>", "homes": {"B": "B 也行"}, "need": [("室友", ["<i>", "x"])], "unknown": False}
    html = board.note(ranked, short, months, said, [("好", ""), ("好", "<u>")], [("省錢優先", 2), ("空間優先", 2)])
    assert "東門站最好&lt;script&gt;" in html and "萬隆站也行" in html and "最在意省錢或空間的話，改選萬隆站" in html and "<u>" not in html and "<i>" not in html


def test_ties_are_not_called_the_best():
    ranked, short, months, html = built(home(1, walk_m=48.0), home(2, walk_m=52.0, walk_station="萬隆", ping=8.0))
    assert "離捷運站最近" not in board.headline(ranked, short, months)[1]
    assert 'data-tag="最近"' not in html[html.index("到捷運站"):html.index("空間")]


def test_headline_without_a_clear_win_gives_a_number():
    cheap = home(1, rent=7000, ping=4.0, management_monthly=None, walk_m=600.0)
    _, why = board.headline(*built(cheap, home(2, rent=14000, walk_station="萬隆", ping=9.0, walk_m=100.0, electric_fee="每度6元"))[:3])
    assert "最平均" not in why
