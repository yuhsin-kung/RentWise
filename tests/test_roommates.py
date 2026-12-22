import pytest

from rentwise import roommates as r


def read(text, kind="雅房", title=""):
    return r.read({"kind": kind, "title": title, "description": text})


def test_the_two_listings_that_started_this():
    first = read("水電瓦斯：台電帳單來與室友均分4份\n室友單純_學生、運動員、補習班老師（3女）\n隔音好，室友愛乾淨！")
    assert (first["group"], first["women"], first["men"]) == (r.WOMEN, 3, 0) and "均分4份" in first["bills"]
    second = read("【室友介紹】\nRoomB｜男生｜上班族｜務實誠懇\nRoomC｜女生｜碩士生｜勤儉樸實\n・出租房型：Room A｜簡約清新雅房")
    assert (second["group"], second["women"], second["men"]) == (r.BOTH, 1, 1) and len(second["quotes"]) == 2 and r.short(second) == "1 女 1 男"


@pytest.mark.parametrize("text,group", [
    ("室友皆女性，單純", r.WOMEN), ("目前皆住北醫女學生", r.WOMEN), ("室友全部女性", r.WOMEN), ("本屋共四房，現住男大生", r.MEN), ("目前有兩位男性房客", r.MEN),
    ("房客有男有女", r.BOTH), ("目前室友是一位可愛的女孩兒+兩位男孩", r.BOTH), ("目前的好室友：\n三位年輕上班族男生、一位正在實習的大學男生", r.MEN),
    ("房客以女生為主", r.SOME), ("室友們都是好相處的單純上班族", r.SOME), ("與另一女房客共用廁所", r.SOME),
    ("A房：工程師\nB房：女學生", r.SOME), ("A 💁🏻\u200d♂上班族\nB 💁🏻\u200d♀上班族", r.BOTH),
    ("限女性", r.UNKNOWN), ("徵女室友一位", r.UNKNOWN), ("希望找到愛乾淨的女生室友", r.UNKNOWN), ("性別友善，男女不拘", r.UNKNOWN), ("室友單純好相處", r.UNKNOWN),
    ("(1) 性別友善，男女不限，無單一性別房源", r.UNKNOWN), ("為確保住戶安全 學生看屋請帶學生證", r.UNKNOWN), ("整棟住戶單純，大多為淡大學生", r.UNKNOWN),
    ("過去房客皆為女生", r.UNKNOWN), ("A房：招租中 限女生\nB房：12800 就是這間", r.UNKNOWN), ("", r.UNKNOWN)])
def test_groups(text, group):
    assert read(text)["group"] == group


def test_only_shared_homes():
    assert read("室友皆女性", "獨立套房")["group"] == r.UNKNOWN
    assert read("室友單純（3女）", "整層住家")["women"] == 3          # 雅房被登成整層住家
    assert read("住戶均為上班族", "整層住家")["group"] == r.UNKNOWN


def test_average_price_is_not_bill_splitting():
    assert read("電費依當期平均電費計算")["bills"] == ""
    assert read("水電瓦斯依帳單室友平分")["bills"]


def test_reading_never_changes_the_shared_default():
    read("室友皆女性")
    assert r.EMPTY == {"group": r.UNKNOWN, "women": 0, "men": 0, "quotes": [], "bills": ""}
