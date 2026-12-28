import numpy as np
import pandas as pd
import pytest

from rentwise import checklist, predict, similar, train
from rentwise.social_housing import CONFIRMED, POSSIBLE, classify, conditions, notice
from test_model import BANDS
from test_similar import HOME, homes


@pytest.mark.parametrize("title, body, tags, expected", [
    ("兆基社會住宅🏠兩房可租補", "", "", CONFIRMED),
    ("社宅可租補免服務費", "", "", CONFIRMED),
    ("兩房", "👑本案件為住都中心社會住宅包租代管計畫👑", "", CONFIRMED),
    ("兩房", "須符合社宅承租資格", "", CONFIRMED),
    ("兩房", "這是社會住宅,免服務費", "", CONFIRMED),
    ("兩房", "只要符合【社宅資格】就可入住", "", CONFIRMED),
    ("兩房", "已經很新", "近捷運、社會住宅、租金補貼", POSSIBLE),
    ("電梯三房可請社宅", "", "", POSSIBLE),
    ("兩房", "(可加入社會住宅,安全有保障)", "", POSSIBLE),
    ("兩房", "符合社會住宅相關資格者,免仲介費", "", POSSIBLE),
    ("屋主自租 仲介社宅勿擾", "", "", None),
    ("優質短租|不做社宅", "", "", None),
    ("兩房", "仲介,社會住宅勿擾,感謝", "", None),
    ("兩房", "房屋仲介,社會住宅,請勿打擾", "", None),
    ("兩房", "本案為一般租 目前非社宅 如符合社宅資格可另外介紹", "", None),
    ("兩房", "★公司服務介紹★ 社會住宅 / 代租代管", "", None),
    ("兩房", "本房屋近央北社宅公車站", "", None),
    ("包租代管公司直租", "歡迎屋主委託包租代管", "", None),
    ("兩房", None, None, None),
])
def test_classify(title, body, tags, expected):
    assert classify(title, body, tags) == expected


def test_limits_follow_the_city():
    assert any("72,604" in x and "992 萬" in x for x in conditions("台北市"))
    assert any("62,125" in x and "708 萬" in x for x in conditions("新北市"))
    assert not any("萬元" in x for x in conditions(None))       # 縣市不明就不寫金額


def test_notice_only_for_social_housing():
    assert notice(None, "臺北市") is None and notice(float("nan")) is None
    assert notice(CONFIRMED, "臺北市")["label"] == "社會住宅，承租須符合資格"
    assert notice(POSSIBLE)["label"] == "可能是社會住宅，請先確認承租資格"


def test_confirmed_is_not_rated():
    assert predict.rate(5000, 10000, "獨立套房", BANDS, CONFIRMED) == predict.SOCIAL
    assert predict.rate(5000, 10000, "獨立套房", BANDS, POSSIBLE) == predict.LABELS[0]
    assert predict.rate(5000, 10000, "獨立套房", BANDS, np.nan) == predict.LABELS[0]


def test_similar_homes_do_not_mix():
    pool = homes({"social_housing": CONFIRMED}, {"social_housing": None}, {"social_housing": POSSIBLE})
    pick = lambda status: set(similar.find_similar({**HOME, "social_housing": status}, pool)["id"])
    assert pick(None) == pick(POSSIBLE) == {2, 3}
    assert pick(CONFIRMED) == {1}


def test_checklist_mentions_eligibility():
    keys = lambda status: {i["key"] for g in checklist.build({"social_housing": status}) for i in g["items"]} & {"social_rules", "social_maybe"}
    assert (keys(CONFIRMED), keys(POSSIBLE), keys(None)) == ({"social_rules"}, {"social_maybe"}, set())


def test_confirmed_is_not_used_for_training():
    pool = homes({"social_housing": CONFIRMED}, {"social_housing": None}, {"social_housing": POSSIBLE})
    assert train.usable(pool).tolist() == [False, True, True]
    assert train.usable(pool.drop(columns="social_housing")).all()      # 舊資料表沒有這一欄也能用
