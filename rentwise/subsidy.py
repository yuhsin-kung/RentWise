"""這間能不能申請租金補貼（租補），以及學生最多能領多少、要符合什麼條件。

判斷依據：591 的「可申請租金補貼」標示，加上房東寫的內容。沒寫就是沒寫，不猜。
金額與條件：115 年度《三百億元中央擴大租金補貼申請書》，新年度公告後要更新這裡的數字。
"""

import re

from rentwise import risk
from rentwise.social_housing import CONFIRMED

YES, NO, ROOFTOP, MIXED, ASK, UNKNOWN = "可申請租補", "刊登內容註明不可申請租補", "頂加難租補", "租補資訊不一致", "租補需另行洽談", "未提及租補"
TAG = "租金補貼"

YEAR, NEXT = 115, 116
INCOME = {"台北市": 61_137, "新北市": 50_700}          # 每人每月平均所得要低於這個數
YOUTH = 1.2                                          # 單身、未滿 40 歲的加碼倍數
FAR = {"三芝區", "平溪區", "石門區", "石碇區", "坪林區", "金山區", "烏來區", "貢寮區", "瑞芳區", "萬里區", "雙溪區"}
SOURCE = ("https://www.planning.ntpc.gov.tw/userfiles/1090400/files/"
          "115%E5%B9%B4%E5%BA%A6%E7%A7%9F%E9%87%91%E8%A3%9C%E8%B2%BC%E7%94%B3%E8%AB%8B%E6%9B%B8.pdf")

DISCUSS = re.compile(r"(?:租補|補[助貼])(?:貓|戶籍|報稅|入籍)?(?:可以?)?(?:面?洽|恰|討論|協商|再?談|另談|私訊)")

# 標題裡單獨列出「租屋補助」四個字，是在打廣告說可以
LABEL = re.compile(r"(?<!\w)(?:租補|租屋補助|租金補貼)(?!\w)")


def status(f):
    """回傳 (結論, 依據)。"""
    text = risk.normalize(f"{f.get('title') or ''}\n{f.get('description') or ''}")
    tagged = TAG in (f.get("tags") or "")
    if "補" not in text and not tagged:
        return UNKNOWN, ""
    banned = risk.search(text, risk.NO_SUBSIDY, risk.NO_SUBSIDY_UNLESS, deny=False)
    rest = text.replace(banned, " ") if banned else text       # 「不可租補報稅」不能又被當成「租補報稅」
    allowed = risk.search(rest, risk.SUBSIDY, risk.SUBSIDY_UNLESS, deny=False)       # 「免仲可租補」的「免」不是否認
    title = risk.normalize(f.get("title") or "")
    if not allowed and not banned and LABEL.search(title):
        allowed = title
    if banned:
        return (MIXED, f"{allowed or '591 標示可申請租金補貼'}／{banned}") if allowed or tagged else (NO, banned)
    if allowed and DISCUSS.search(allowed):
        return ASK, allowed
    if allowed or tagged:
        return (ROOFTOP if f.get("is_rooftop_addition") == 1 else YES), allowed or "591 標示：可申請租金補貼"
    talk = DISCUSS.search(text)
    return (ASK, risk.clause_at(text, talk.start(), talk.end())) if talk else (UNKNOWN, "")


def student_amount(city, district):
    """單身、未滿 40 歲、沒有弱勢身分的人，每月最多能領多少。"""
    base = 3_000 if city == "台北市" else 2_000 if district in FAR else 2_400
    return round(base * YOUTH)


EXPLAIN = {
    YES: "刊登內容註明可申請，實際補貼資格仍以政府審查結果為準。",
    NO: "建議以尚未扣除補貼的租金估算支出。租約不得限制房客申請租金補貼，房屋本身仍須符合補貼規定。",
    ROOFTOP: "刊登雖註明可申請租金補貼，但此房源為頂樓加蓋。自 115 年起，頂樓加蓋及違建不受理新申請。建議以未扣除補貼的租金估算支出。",
    MIXED: "刊登內容對租補的說明不一致，建議簽約前先確認房屋是否符合申請條件。",
    ASK: "房東表示租補需另行洽談。建議簽約前先釐清細節，並確認租約未限制房客申請。",
    UNKNOWN: "刊登內容未提及租補。租約不得禁止房客申請，建議簽約前確認房屋是否符合補貼規定。",
}


def notice(f):
    """給詳細頁用。"""
    result, quote = status(f)
    most = student_amount(f["city"], f["district"])
    text = EXPLAIN[result]
    if f.get("social_housing") == CONFIRMED:
        text += "社會住宅包租代管的承租人改領租金補貼後，原租金補助將停發，兩者不得同時領取。"
    after = f["rent"] - most if result == YES and not f.get("after_subsidy") and f.get("social_housing") != CONFIRMED and f["rent"] > most else None
    return {"status": result, "quote": quote, "text": text, "most": most, "after": after, "source": SOURCE,
            "conditions": [f"所得計算對象為本人、配偶及未成年子女，不含父母。每人每月平均所得須低於 {INCOME[f['city']]:,} 元。",
                           "本人、配偶及未成年子女名下均無自有住宅。",
                           "出租人或屋主不得為申請人的直系親屬，例如父母或祖父母。",
                           "承租套房或雅房也可申請，須備有租約並實際居住。",
                           "不得同時領取其他政府住宅補助。"],
            "note": f"金額和條件是 {YEAR} 年度的規定，受理到 {YEAR} 年 12 月 31 日，{NEXT} 年要重新申請。實際以政府審查為準。"}
