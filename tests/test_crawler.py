from datetime import datetime

from rentwise import crawl_591 as c

NOW = datetime(2026, 12, 21, 9)
PAGE = """<h1>套房 0912-345-678</h1><div class="house-price"><strong>9,500</strong> 元/月 押金二個月租金</div>
<div class="pattern"><span>8坪</span><span>3F/5F</span><span>公寓</span></div>
<div class="address"><span class="load-map">士林區文林路</span></div>
<div class="contact-info"><span class="name">仲介: 王小姐</span></div>
<div class="house-condition-content"><div class="article"><p>採光好</p><p>聯絡電話 0912345678</p></div></div>"""


def test_detail_page_without_contact_data():
    row = c.parse_detail(PAGE, 1)
    assert (row["rent"], row["ping"], row["floor"], row["total_floor"]) == (9500, 8, "3F", 5)
    assert (row["district"], row["road"], row["poster_type"]) == ("士林區", "文林路", "仲介")
    assert row["description"] == "採光好"
    assert "0912" not in str(row) and "王" not in str(row)


def test_page_without_listing_returns_none():
    assert c.parse_detail("<html></html>", 1) is None


def test_dates():
    assert c.to_date("12月30日", NOW) == "2025-12-30"
    assert c.to_date("2天前", NOW) == "2026-12-19"
    assert c.to_date("", NOW) is None


def test_mask_keeps_normal_numbers():
    assert c.clean_title("月租12000元 電費一度6元") == "月租12000元 電費一度6元"
    assert "0912" not in c.clean_title("意者０９１２３４５６７８")
