"""辨識 591 上的社會住宅（多為政府的包租代管計畫），並說明承租資格。

社會住宅要符合資格才能租，租金也可能受計畫限制，不能和一般房源比行情。
「包租代管」本身只是業者的服務，沒有提到社會住宅就不算。
"""

import re
import unicodedata

CONFIRMED = "社會住宅"          # 標題或內文寫明是社會住宅
POSSIBLE = "可能是社會住宅"      # 只有標籤，或寫「可申請」「符合資格免服務費」

SH = r"(?:社會住宅|社會宅|社宅)"
# 只是地名、公司服務項目，或叫社宅業者不要來電
NOISE = re.compile(
    rf"企業社宅|(?:近|鄰近|旁|對面)[^\n,。、]{{0,6}}{SH}|{SH}(?:公車)?站"
    rf"|(?:仲介|房仲)?[^\n,。]{{0,6}}{SH}[^\n,。]{{0,12}}(?:勿|打擾|高抬貴手)|{SH},請勿[^\n]*"
    rf"|(?:婉拒|謝絕|拒絕|不接|不要)[^\n,。]{{0,6}}{SH}[^\n,。]*")
NOT_SOCIAL = re.compile(rf"(?:非|不是|不做|不加入){SH}")
MAYBE = re.compile(
    rf"(?:可以?|能|歡迎|配合)(?:申請|申辦|加入|辦理?|請|做|承租|協助)?[^\n,。]{{0,8}}{SH}|{SH}(?:也|皆|都)?可(?!租補|報|入|寵|養|申請租|\w?貓)"
    rf"|(?:如|若|只要)?符合[^\n,。]{{0,6}}{SH}[^\n]{{0,8}}(?:免|不收|不用|不需)")
SURE = re.compile(
    rf"(?:此|本|這)(?:物件|案件|案|房源|房屋|屋)?(?:為|是|屬)[^\n,。]{{0,10}}{SH}|{SH}(?:案件|物件)"
    rf"|{SH}[^\n]{{0,16}}(?:申請條件|承租條件|承租資格|租客資格|基本條件|房客申請書|申請書)|{SH}承租人"
    rf"|(?:須|需|必須|確認)[^\n,。]{{0,6}}符合[^\n,。]{{0,4}}{SH}|{SH}[^\n]{{0,12}}(?:須|需)[^\n]{{0,4}}符合"
    rf"|符合[^\n,。]{{0,4}}{SH}資?格?[^\n,。]{{0,4}}(?:就|才|方|始)可"
    rf"|{SH}包租代管(?:計[畫劃]|第.{{1,2}}期)|{SH}計[畫劃]第.{{1,2}}期")


def classify(title, description="", tags=""):
    """回傳 CONFIRMED、POSSIBLE，或 None（沒有提到，不代表一定不是）。"""
    title, body = (NOISE.sub(" ", unicodedata.normalize("NFKC", t or "").replace("\ufe0f", "")) for t in (title, description))
    if NOT_SOCIAL.search(title) or NOT_SOCIAL.search(body):
        return None
    if SURE.search(title + "\n" + body) or (re.search(SH, title) and not MAYBE.search(title)):
        return CONFIRMED
    if re.search(SH, title) or MAYBE.search(body) or re.search(SH, tags or ""):
        return POSSIBLE
    return None


# ---------- 承租資格 ----------

# 115 年度，新臺幣元；住宅補貼對象一定所得及財產標準第五條附表一（115 年 6 月 11 日修正）
YEAR = 115
LIMITS = {
    "臺北市": {"income": 72_604, "movable": 7_560_000, "real_estate": 9_920_000},
    "新北市": {"income": 62_125, "movable": 4_710_000, "real_estate": 7_080_000},
}
SOURCE = "https://udd.gov.taipei/events/eg4jnku-21042"


def conditions(city=None):
    """包租代管計畫的承租資格。縣市不明時不寫金額。"""
    limit = LIMITS.get((city or "").replace("台", "臺"))
    money = (f"家庭每人每月平均所得低於 {limit['income']:,} 元、動產低於 {limit['movable'] // 10_000} 萬元、"
             f"不動產低於 {limit['real_estate'] // 10_000} 萬元（{YEAR} 年度，{city.replace('台', '臺')}）。") if limit else "家庭所得與財產須低於當地公告的上限。"
    return ["已成年、在國內設有戶籍的國民（未成年有少數例外）。",
            "本人、配偶，以及兩人戶籍內的直系親屬都要列入計算。",
            "上述家庭成員在臺北市、新北市、基隆市、桃園市都沒有自有住宅。",
            money,
            "不能同時承租其他社會住宅或政府出租住宅；已經在領其他政府住宅補貼的，多半要先放棄。"]


def remind(status):
    """各頁共用的一句提醒。只是可能的，不能寫得像確定；沒有提到就是空字串。"""
    return {CONFIRMED: "社會住宅，承租須符合資格", POSSIBLE: "可能是社會住宅，請先確認承租資格"}.get(status, "")


def notice(status, city=None):
    """給詳情頁用：標示、說明、資格、來源。一般房源回傳 None。"""
    if status not in (CONFIRMED, POSSIBLE):
        return None
    text = ("承租這間社會住宅須符合資格，租金不與一般房源比較。" if status == CONFIRMED
            else "刊登內容提到社會住宅，但未說明承租資格。建議看房前先確認是否開放一般身分申請。")
    return {"label": remind(status), "text": text,
            "conditions": conditions(city), "note": "以上為一般條件，實際資格以各期計畫公告及業者審查結果為準。", "source": SOURCE}
