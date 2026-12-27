import pytest

from rentwise import risk
from rentwise.clean import kind_mismatch

SAMPLE = "近捷運站，生活機能佳，五樓採光漂亮，爬樓梯當運動，電費一度六元，水費每月兩百，限女性，無法開伙，頂樓另有加蓋空間可供使用。"


def keys(text, title="", **fields):
    return {x.key for x in risk.analyze(text, title, fields).findings}


def get(text, key, **fields):
    return next(x for x in risk.analyze(text, "", fields).findings if x.key == key)


def test_example_from_the_proposal():
    found = {x.key: x for x in risk.analyze(SAMPLE).findings}
    assert set(found) == {"electric", "rooftop_maybe", "stairs", "no_cook", "female_only"}
    assert found["electric"].title == "電費每度 6 元"
    assert found["stairs"].level == risk.MAYBE and found["stairs"].quote == "爬樓梯當運動"


# 下列句子都改寫自抽查時真正誤判或漏抓的房源
@pytest.mark.parametrize("text,key", [
    ("非頂樓加蓋，安靜", "rooftop"), ("不是頂樓加蓋", "rooftop"), ("無電梯公寓4樓(上一層有頂加)", "rooftop"),
    ("熟悉頂層客戶需求", "rooftop"), ("可租補 無法寵物 請見諒", "no_subsidy"), ("依身分別不同每月補助2,000", "no_subsidy"),
    ("不在戶籍內的不算", "no_household"), ("禁寵可報稅", "no_tax"), ("禁菸⭕寵物可貓", "no_pet"), ("可開伙(不可明火)", "no_cook"),
    ("無須與其他住戶共用洗衣設備", "shared_washer"), ("不必擔心和人共用衛浴", "shared_bath"), ("4.凶宅保障(建立凶宅警示系統)", "unnatural_death"),
    ("3.漏水協助處理", "leak"), ("不是無窗房", "no_window"), ("附無窗簾桿", "no_window"), ("近機場捷運A9站", "noise"),
    ("簽約時可抵扣押金", "penalty"), ("限正職或學生", "no_student"), ("免仲介費", "agent_fee")])
def test_not_fooled(text, key):
    assert key not in keys(text)


@pytest.mark.parametrize("text,key", [
    ("明德站3分鐘\"頂加\"套房", "rooftop"), ("樓層:公寓4樓頂加", "rooftop"), ("不可設籍租補", "no_subsidy"), ("❌無租補", "no_subsidy"),
    ("不可設籍租補", "no_household"), ("不入籍，不報稅", "no_tax"), ("不入籍，不報稅", "no_household"), ("氣窗 無對外窗", "no_window"),
    ("大間有窗是對走道", "no_window"), ("禁養吸菸寵物烹飪", "no_pet"), ("洗衣機(4個女生共用)", "shared_washer"), ("浴室四人共用", "shared_bath"),
    ("屋頂漏水將完成修繕後交付", "leak"), ("公用電費4住戶均分", "public_electric"), ("大套房60000/學期", "lump_sum"),
    ("成交收取半個月服務費", "agent_fee"), ("押金三個月", "deposit"), ("垃圾代收 - $500/月 另計", "other_fee"), ("看屋請攜帶工作證明", "no_student")])
def test_catches(text, key):
    assert key in keys(text)


@pytest.mark.parametrize("text,price", [
    ("電費一度六元", 6), ("電費:5.5元/度", 5.5), ("每度5元", 5), ("電錶每度$5另計", 5), ("台電帳單", None), ("5樓 度假風", None)])
def test_electric_price(text, price):
    assert risk.electric_price(risk.normalize(text))[0] == price


def test_quote_is_not_cut_at_thousands_separator():
    assert "1,600元" in get("退租清潔費:1,600元", "cleaning").quote


def test_field_beats_guess():
    assert "no_pet" not in keys("禁養大型寵物", can_pet=1)
    assert "stairs" not in keys("爬樓梯當運動", has_elevator=1, floor_no=5)
    assert "走樓梯至 5 樓" in get("採光好", "stairs", has_elevator=0, floor_no=5, floor="5F").title


def test_conflicts():
    assert "18,000" in get("月租:18,000元", "rent_conflict", rent=15000).title
    assert "rent_conflict" not in keys("月租:15,000元", rent=15000)
    assert "rent_conflict" not in keys("A房租金12000 B房租金15000", rent=10000)
    assert "lift_conflict" in keys("有電梯", has_elevator=0, floor_no=5)
    assert "metro_conflict" in keys("捷運站步行1分鐘", metro_distance_m=400)
    assert "metro_conflict" not in keys("捷運站騎車1分鐘", metro_distance_m=400)


# 標題取自真實房源
@pytest.mark.parametrize("kind,title,bedrooms,ping,wrong", [
    ("整層住家", "只租單身女生,1樓有裝潢,雅房,共用廚房客餐廳!", 1, 31.59, True), ("整層住家", "景安捷運站透天厝分租二樓(整層出租)", 3, 28.3, False),
    ("整層住家", "士林捷運×福林橋", 4, 6, True), ("整層住家", "溫馨大套房", 1, 9, False), ("整層住家", "租屋補助、共用飲水機", 2, 10, False),
    ("獨立套房", "超值三房兩廳、可貓", None, 27, True), ("獨立套房", "精緻套房(另有兩房一廳格局)", None, 10, False), ("分租套房", "電梯大樓四房可合租", None, 6, False),
    ("獨立套房", "限女2F雅房/士林站600m", None, 5.5, True), ("分租套房", "近士林捷運站套雅房出租", None, 4.5, False), ("獨立套房", "大安302房", None, 7, False),
    ("雅房", "登林路美套房", None, 6, True), ("雅房", "大採光陽台半套房", None, 10, False), ("雅房", None, None, None, False)])
def test_kind_mismatch(kind, title, bedrooms, ping, wrong):
    assert bool(kind_mismatch(kind, title, bedrooms, ping)) == wrong


def test_kind_mismatch_is_shown_once():
    r = risk.analyze("雅房出租 共用衛浴", "限女雅房", {"kind": "獨立套房"})
    assert [x.title for x in r.findings if x.key == "kind_conflict"] == ["欄位是獨立套房，但標題寫雅房"]


def test_walking_distance_beats_straight_line():
    # 直線 200 公尺看似合理，但實際要繞路
    title = get("捷運站步行3分鐘", "metro_conflict", metro_distance_m=200, walk_m=900, walk_station="中山").title
    assert "依道路估算，距離約 900 公尺" in title and "11 分鐘" in title
    assert "metro_conflict" not in keys("捷運站步行5分鐘", walk_m=420, walk_station="中山")
    assert "metro_conflict" in keys("近捷運", walk_m=2000, walk_station="中山")
    r = risk.analyze("套房", "", {"walk_m": 400.0, "walk_station": "中山", "walk_exit": "4"})
    assert ("步行至中山站 4 號出口約 5 分鐘", "依地圖路線估算") in r.positives


# 抽查時真正誤判的句子：不是在講走到現有的捷運站
@pytest.mark.parametrize("text", [
    "YouBike站點 步行2分鐘", "凌雲五村站走路2分鐘", "步行約4分鐘達「社子市場站」", "明年完工萬大線捷運站步行3分鐘", "近捷運環狀線 Y3 站(馬明潭站)", "捷運站公車5分鐘", "【附近捷運】", "最近捷運站徐匯中學"])
def test_only_existing_metro_counts_as_exaggeration(text):
    assert "metro_conflict" not in keys(text, walk_m=2000, walk_station="中山")


def test_later_metro_sentence_is_still_checked():
    assert "metro_conflict" in keys("YouBike站點 步行2分鐘\n捷運中山站步行3分鐘", walk_m=900, walk_station="中山")


def test_rooftop_ineligibility_is_not_called_a_red_line():
    x = get("頂樓加蓋無法申請租屋補助", "no_subsidy")
    assert x.category == "租約條件" and not x.law


def test_unknown_is_reported_as_missing_not_as_risk():
    r = risk.analyze("溫馨套房出租")
    assert not r.findings and {"electric", "deposit", "window"} <= {x.key for x in r.missing}
    assert all(x.level == risk.MISSING for x in r.missing) and r.score == 85


def test_nan_fields_are_unknown():
    nan = float("nan")
    assert risk.analyze("採光好", None, {"equipment": nan, "kind": "雅房", "has_ac": 0, "floor_no": nan}).score > 0


def test_restrictions_do_not_lower_score():
    assert risk.analyze("限女性").score == risk.analyze("歡迎詢問").score


def test_contact_details_are_masked():
    assert "0912" not in risk.normalize("電話0912-345-678")


def test_cheap_price_is_flagged():
    assert "too_cheap" in {x.key for x in risk.analyze("套房", price_rating="明顯低於預估行情").findings}


def test_tips_are_precautions_not_questions():
    """注意事項要寫能做的事，不是拿一看就知道的事去問房東。"""
    tips = [r[9] for r in risk.RULES] + risk.analyze(SAMPLE).tips + risk.analyze("地下室套房", "", {"kind": "獨立套房"}).tips
    assert not [t for t in tips if "？" in t or "?" in t or "問房東" in t]


def fee(description="", **fields):
    report = risk.analyze(description, "", {"rent": 20000, **fields})
    found = [x for x in report.findings if x.key == "agent_fee"]
    return found[0].title if found else None, "免仲介費" in [name for name, _ in report.positives]


@pytest.mark.parametrize("field, text, title, free", [
    ("收取服務費", "", "成交後需支付仲介服務費，金額未提供", False),
    ("收取服務費", "帶看不收服務費,成交收半個月服務費", "成交後需支付仲介服務費，約 10,000 元", False),
    ("收取服務費", "成交後均\n酌收半個月租金\n作為服務費", "成交後需支付仲介服務費，約 10,000 元", False),
    ("半個月租金", "帶看免服務費", "成交後需支付仲介服務費，約 10,000 元", False),
    ("1個月租金", "", "成交後需支付仲介服務費，約 20,000 元", False),
    ("6,500元", "", "成交後需支付仲介服務費，約 6,500 元", False),
    ("不收服務費", "", None, True),
    ("不收服務費", "成交酌收服務費", "服務費資訊不一致", False),
    ("收取服務費", "免仲介服務費", "服務費資訊不一致", False),
    (None, "免仲介費", None, True),
    (None, "屋主自租 不額外收服務費用", None, False),
    (None, "帶看不收服務費", None, False),
    (None, "若順利成交,將酌收服務費", "成交後需支付仲介服務費，金額未提供", False),
    (None, "", None, False)])
def test_service_fee_follows_the_591_field(field, text, title, free):
    assert fee(text, service_fee=field) == (title, free)


@pytest.mark.parametrize("text,rent,hit", [
    ("雙租補後$12300 (實際$19500)", 12300, True), ("13000是補助後價格,補助前25000", 13000, True), ("（刊登價格為已扣除雙租補後價格）", 16800, True),
    ("目前租金已是計算租屋補助後的每月實際支付金額", 32900, True), ("大雅房 $11,000（租補後$7,400）", 11000, False), ("可申請租補", 9000, False), ("雙租屋補助後租金:40000-10000元=30000元", 40000, False)])
def test_rent_after_subsidy(text, rent, hit):
    assert bool(risk.after_subsidy(text, rent)) is hit
    assert ("after_subsidy" in {x.key for x in risk.analyze(text, "", {"rent": rent}).findings}) is hit


@pytest.mark.parametrize("text,has", [
    ("垃圾代收", True), ("大樓代收垃圾，不用自己追垃圾車", True), ("♻垃圾集中處理 免追垃圾車", True), ("有代收垃圾 無代收包裹", True),
    ("代收垃圾無需北市垃圾袋", True), ("垃圾代收 可以選擇自己丟", True),
    ("【垃圾代收費】需自行追垃圾車", False), ("垃圾代收:無", False), ("垃圾處理：自理", False), ("垃圾需自行處理", False), ("【垃圾】無代收服務", False),
    ("沒有垃圾代收", False), ("垃圾自行追垃圾車(歡迎使用懶人殿堂專人代收垃圾&包裹)", False), ("近公園", False)])
def test_trash_pickup(text, has):
    assert bool(risk.trash_pickup(risk.normalize(text))) == has
    assert ("有垃圾代收" in dict(risk.analyze(text, "", {}).positives)) == has


@pytest.mark.parametrize("text,asked", [
    ("看房前請先匯款訂金2000元", True), ("需先付訂金才能看房", True), ("先匯款再安排看屋", True), ("請勿在看房前支付任何訂金", False), ("看屋不用先匯款才能看屋", False),
    ("⚠ 看房前或匯款前請務必確認房屋及出租人", False), ("若有人要求匯款才能預約看房,請勿相信", False), ("本房屋不需預付訂金即可看房", False), ("#看房前匯款是詐騙", False), ("未看房前不接受付定", False)])
def test_paying_before_viewing_is_not_confused_with_scam_warnings(text, asked):
    assert ("prepay" in {x.key for x in risk.analyze(text).findings}) == asked


def test_window_facing_a_hallway_is_not_called_windowless():
    get = lambda text: next(x for x in risk.analyze(text).findings if x.key == "no_window")
    assert (get("窗戶面向走道").title, get("窗戶面向走道").level) == ("窗戶可能未直接面向戶外", risk.MAYBE)
    assert (get("房間無對外窗").title, get("房間無對外窗").level) == ("沒有對外窗", risk.SURE)


def test_payment_warning_comes_first_and_electricity_is_one_block():
    from rentwise import ui
    report = risk.analyze("冷氣電費另外計算，電費每度6.5元。看房前請先匯款訂金2000元。")
    html = ui.findings(report)
    assert "請暫緩付款" in ui.urgent(report) and "看房前" not in html
    assert html.count("電費計算方式") == 1 and html.count(risk.LAW["electric"]) == 1 and "冷氣電費另外計算" in html and "每度6.5元" in html
    assert sum("電費單" in x for x in report.tips) == 1
    assert "電費計算方式" not in ui.findings(risk.analyze("電費每度6.5元")) and ui.urgent(risk.analyze("電費每度6.5元")) == ""
    assert ui.findings(risk.analyze("看房前請先匯款訂金2000元")) == ""          # 不能一邊警告、一邊說沒有明顯風險
