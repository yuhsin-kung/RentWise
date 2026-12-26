import json

import pandas as pd
import pytest

from rentwise import clean as c


@pytest.mark.parametrize("text,total,expected", [
    ("3F", 5, 3), ("B1", 5, -1), ("頂層加蓋", 4, 5), ("整棟", 3, None), (None, 5, None)])
def test_floor(text, total, expected):
    assert c.parse_floor(text, total) == expected


@pytest.mark.parametrize("text,expected", [
    ("平均6元/度", 6), ("一度5元", 5), ("5.5/度", 5.5), ("每度6元", 6), ("臺電繳費", None), ("平分賬單", None), (None, None)])
def test_electric(text, expected):
    assert c.parse_electric(text) == expected


def test_unknown_fee_is_not_zero():
    assert c.parse_monthly_fee("無") == 0
    assert c.parse_monthly_fee("1,000元/月") == 1000
    assert c.parse_monthly_fee(None) is None


def test_deposit_and_lease():
    assert c.parse_deposit("二個月租金", 10000) == 20000
    assert c.parse_deposit("面議", 10000) is None
    assert [c.parse_lease_months(s) for s in ("一年", "半年", "兩年", "3年", "1個月")] == [12, 6, 24, 36, 1]


def test_chinese_numbers_and_roc_date():
    assert [c.cn_number(s) for s in ("三", "十", "十二", "二十", "二十一", "全")] == [3, 10, 12, 20, 21, None]
    assert str(c.roc_date("1140512").date()) == "2025-05-12"
    assert pd.isna(c.roc_date("1141399"))


def listing(id, **changes):
    row = dict(id=id, district="士林區", road="文林路", kind="獨立套房", rent=15000, ping=8.0, floor="3F",
               total_floor=5, layout=None, lat=25.09, lng=121.52, updated_at="2026-12-01", posted_at="2026-11-01",
               images="[]", description="近捷運採光好家電齊全可租補")
    return {**row, **changes}


def flags(*rows):
    df = pd.DataFrame(rows)
    sure, maybe = c.mark_duplicates(df)
    return sure.tolist(), maybe.tolist()


def test_different_floor_is_never_duplicate():
    assert flags(listing(1), listing(2, floor="4F")) == ([0, 0], [0, 0])


def test_same_description_keeps_the_latest():
    assert flags(listing(1), listing(2, updated_at="2026-12-10")) == ([1, 0], [0, 0])


def test_same_specs_without_evidence_is_only_maybe():
    sure, maybe = flags(listing(1), listing(2, description="頂級裝潢管理嚴謹每週打掃歡迎上班族"))
    assert sum(sure) == 0 and sum(maybe) == 1


def test_shared_photo_is_evidence():
    photo = json.dumps(["https://example.test/a.jpg"])
    sure, _ = flags(listing(1, images=photo), listing(2, images=photo, description="完全不同的另一段文字內容"))
    assert sum(sure) == 1


def test_window_flag_distinguishes_unknown():
    find = lambda t: c.text_flag(t, r"對外窗", r"無對外窗")
    assert (find("有對外窗"), find("無對外窗"), find("採光好")) == (1, 0, None)


@pytest.mark.parametrize("title,expected", [
    ("行天宮黃金店面", 1), ("2樓辦公室出租", 1), ("近小七店面套房", 0), ("大四房住辦皆宜", 0), ("採光套房", 0),
    ("車位出租石牌捷運站出口即到家全新豪宅電梯", 1), ("海研A3光點地下4樓車位出租4000元含管理費", 1), ("近三重站B2車位", 1),
    ("弘輝大境大兩房+車位出租", 0), ("屋主自租另有車位出租", 0), ("租金含車位", 0), ("可另租車位", 0), ("電梯兩房附B1車位", 0)])
def test_commercial(title, expected):
    assert c.is_commercial(title) == expected


def test_garbled_bedroom_count_is_unknown():
    raw = pd.DataFrame([dict(listing(i, layout=x), title="邊間公寓") | dict.fromkeys(
        ["age", "electric_fee", "management_fee", "rent_includes", "deposit", "min_lease", "elevator", "cooking", "pets", "equipment"])
        for i, x in enumerate(["21房1廳1衛", "3房1廳1衛"])]).astype({"elevator": object, "cooking": "string", "rent_includes": "string", "equipment": "string"})
    assert c.clean_listings(raw)["bedrooms"].isna().tolist() == [True, False]


def test_rental_service():
    raw = pd.Series(["一般轉租", "一般代管", "一般包租", "", None])
    assert c.rental_service(raw).tolist() == ["一般包租代管"] * 3 + ["未標示"] * 2


@pytest.mark.parametrize("service,note,expected", [
    ("社會住宅代管", "", True), ("社會住宅包租轉租", None, True), (None, "此為新北市社會住宅包租代管計畫之物件", True),
    ("一般代管", "此案原為社會住宅代租代管案件，因資格不符轉成一般代管", False), ("一般轉租", None, False), (None, None, False)])
def test_is_social_housing(service, note, expected):
    assert c.is_social_housing(pd.Series([service], dtype=object), pd.Series([note], dtype=object)).tolist() == [expected]


@pytest.mark.parametrize("field, text, expected", [
    ("不收服務費", "", 0), ("半個月租金", "", 10000), ("1個月租金", "", 20000), ("23,345元", "", 23345),
    ("收取服務費", "", None), ("收取服務費", "成交收取半個月服務費", 10000), ("收取服務費", "免仲介費,省下半個月服務費", None), (None, "", None)])
def test_service_fee_amount(field, text, expected):
    assert c.parse_service_fee(field, 20000, text) == expected


def test_duplicates_survive_missing_description_and_photos():
    """描述或照片是空的時，pandas 讀出來是 NaN；曾經讓整個每小時更新停住。"""
    row = dict(description=float("nan"), images=float("nan"))
    assert c.same_listing(row, row) is False
    assert c.same_listing({**row, "images": '["a.jpg"]'}, {**row, "images": '["a.jpg"]'}) is True


def test_same_photo_on_another_host_counts_as_the_same():
    a, b = (dict(description=x, images=json.dumps([f"https://img{n}.591.com.tw/house/1.jpg"])) for n, x in ((1, "甲"), (2, "完全不同")))
    assert c.same_listing(a, b) is True
    assert c.photo_list('["https://img1.591.com.tw/house/1.jpg", "https://img2.591.com.tw/house/1.jpg"]') == ["https://img1.591.com.tw/house/1.jpg"]
