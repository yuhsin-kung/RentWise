import pytest

from rentwise import risk, subsidy
from rentwise.social_housing import CONFIRMED


@pytest.mark.parametrize("text,expected", [
    ("可租補", subsidy.YES), ("可報稅、可申請租金補貼", subsidy.YES), ("可寵/租補", subsidy.YES), ("松山🚉租補報稅入籍", subsidy.YES), ("歡迎租補", subsidy.YES),
    ("雙租補", subsidy.YES), ("免服務費可租補", subsidy.YES), ("全新家具可租補", subsidy.YES), ("不能養寵物可租補", subsidy.YES), ("可入戶籍/租補不限制", subsidy.YES), ("可租補 無法寵物", subsidy.YES), ("【優質3房】補助入籍★獨立陽台", subsidy.YES),
    ("不可租補", subsidy.NO), ("不可租補報稅", subsidy.NO), ("不入戶籍、不報稅、無租補", subsidy.NO), ("租屋補助:不可", subsidy.NO), ("不租補", subsidy.NO),
    ("這邊沒辦法租補跟入戶籍", subsidy.NO), ("沒租屋補助", subsidy.NO),
    ("可租補，三樓頂加不能租補", subsidy.MIXED),
    ("補助洽★獨洗陽台", subsidy.ASK), ("租補可談", subsidy.ASK), ("租屋補助可討論", subsidy.ASK),
    ("", subsidy.UNKNOWN), ("附近有補習班", subsidy.UNKNOWN), ("水費多退少補", subsidy.UNKNOWN), ("屋主補助冷氣 2,000 元", subsidy.UNKNOWN),
    ("免仲可租補", subsidy.YES), ("象山🌟租補稅🌟採光", subsidy.YES), ("☑租補☑戶籍", subsidy.YES), ("🚫禁寵物|❌租補|❌報稅", subsidy.NO), ("✅需要租補者不適合這間喔", subsidy.NO),
    ("本物件不提供入戶籍及申請租屋補助。", subsidy.NO), ("沒有提供租屋補助及設戶籍", subsidy.NO), ("租金補助可以協商", subsidy.ASK), ("傢俱要補可談", subsidy.UNKNOWN), ("沒有租屋補貼", subsidy.NO), ("可申請租屋補助，若不申請租補可調降租金", subsidy.YES),
    ("帶看屋、享租屋補助", subsidy.UNKNOWN), ("租金補貼可參考300億試算網站", subsidy.UNKNOWN), ("須符合資格可承租領補貼", subsidy.UNKNOWN)])
def test_status_from_text(text, expected):
    assert subsidy.status({"title": "套房", "description": text})[0] == expected


def test_label_in_title_counts_as_yes():
    assert subsidy.status({"title": "秒殺🔥科技大樓站✦租屋補助✦雙採光"})[0] == subsidy.YES
    assert subsidy.status({"title": "套房", "description": "【租屋補助】申請資格"})[0] == subsidy.UNKNOWN


def test_tag_counts_but_does_not_hide_a_ban():
    assert subsidy.status({"tags": "近捷運、租金補貼"}) == (subsidy.YES, "591 標示：可申請租金補貼")
    assert subsidy.status({"tags": "租金補貼", "description": "不可租補"})[0] == subsidy.MIXED
    assert subsidy.status({"tags": "租金補貼", "is_rooftop_addition": 1})[0] == subsidy.ROOFTOP
    assert subsidy.status({"tags": "租金補貼", "description": "不能租補者可小議"})[0] == subsidy.YES


@pytest.mark.parametrize("city,district,most", [("台北市", "大安區", 3600), ("新北市", "板橋區", 2880), ("新北市", "金山區", 2400)])
def test_student_amount(city, district, most):
    assert subsidy.student_amount(city, district) == most


def test_notice_only_subtracts_when_it_makes_sense():
    f = {"city": "台北市", "district": "大安區", "rent": 15000, "description": "可租補"}
    assert subsidy.notice(f)["after"] == 11400
    for change in ({"description": "不可租補"}, {"description": ""}, {"after_subsidy": True}, {"social_housing": CONFIRMED}, {"is_rooftop_addition": 1}):
        assert subsidy.notice({**f, **change})["after"] is None
    assert "停發" in subsidy.notice({**f, "social_housing": CONFIRMED})["text"]


def test_risk_and_subsidy_agree():
    report = risk.analyze("不可租補報稅", "", {})
    assert "no_subsidy" in {x.key for x in report.findings} and "可以申請租金補貼" not in dict(report.positives)
    assert "no_subsidy" not in {x.key for x in risk.analyze("無法租補的好租客可小議", "", {}).findings}


@pytest.mark.parametrize("text", ["!!此物件租補不會過!!", "此房間租屋補助送了也不會過", "租補申請不了", "租金補貼過不了", "租補戶籍不行喔"])
def test_subsidy_that_will_be_rejected(text):
    assert subsidy.status({"description": text})[0] == subsidy.NO


def test_subsidy_depending_on_review_is_not_a_no():
    assert subsidy.status({"description": "可自行申請租金補助(會不會過還是看政府審核)"})[0] == subsidy.YES
    assert subsidy.status({"description": "可租屋補助,不能養寵物"})[0] == subsidy.YES


def test_title_does_not_blame_the_landlord():
    from rentwise import ui
    html = ui.subsidy_box(subsidy.notice({"city": "新北市", "district": "蘆洲區", "rent": 12500, "description": "此物件租補不會過"}))
    assert "刊登註明不可申請租金補貼" in html and "房東不讓" not in html
