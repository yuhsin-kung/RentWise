"""費用試算：每個月實際要付多少、搬進去第一個月要準備多少。

每一筆都分成四種，畫面上也照這樣標：
    寫明：房東或 591 欄位寫的
    估算：沒寫金額，用下面的假設算
    自填：使用者自己填的
    沒寫：連有沒有都不知道，不算進總額，另外列出來提醒
"""

import re
import unicodedata

from rentwise import risk, roommates, subsidy
from rentwise.clean import parse_electric

SURE, GUESS, MINE, UNKNOWN = "寫明", "估算", "自填", "沒寫"

# 台電住宅累進電價（每月度數上限, 平常每度, 夏月每度），114 年 10 月 1 日起適用。
# 官方電價表的網頁讀不到，數字取自兩個引用該表的網站並互相核對；調整後要更新。
TIERS = [(120, 1.78, 1.78), (330, 2.26, 2.55), (500, 3.13, 3.80), (700, 4.24, 5.14), (1000, 5.27, 6.44), (float("inf"), 7.03, 8.86)]
HOT_MONTHS = 4                    # 夏月是 6 到 9 月
SOURCE = "https://powermeow.com.tw/rate/how-much-per-kwh/"

# 以下是試算用的假設，不是統計值；用電量可以在畫面上改
NORMAL, SUMMER = 100, 250         # 每人每月用電度數
HOUSEHOLD = 4                     # 雅房、分租套房一戶當作住幾個人，決定累進電價算到哪一級
WATER = 100                       # 每人每月。約 6 度（每天 200 公升）× 12.14 元，再加基本費和污水費
TAP, TAP_PRICE = 6, 12.14          # 一人每月用水度數，和每度的水費
FARE, WASH = 40, 60               # 通勤一天的交通費、自助洗衣一次；沒填天數和次數就不計
WEEKS = 52 / 12                   # 一個月幾週
INTERNET = 600                    # 一戶每月
GAS = 150                         # 每人每月
DEPOSIT_LIMIT = 2                 # 押金法定上限是 2 個月

INCLUDES = re.compile(r"(?:含|包(?!裹))(?:括|含)?[^\n,。;公冷]{0,3}(?:水、?電|電費)(?!視|器|梯)")
NOT_REALLY = re.compile(r"[不未]\s*(?:包|含)|公共|公用|公電|公設|另計|另付|以台電|依台電|帳單|自繳|度")
COOLING = re.compile(r"冷氣[^\n。]{0,12}(?:另|度|計|自付)|(?:只需|僅)[^\n。]{0,6}冷氣")


# 591 的水費、電費欄位空白，但房東在描述裡寫了怎麼收
HOW = r"均分|均攤|平分|平攤|分攤|分擔|帳單|計[價費算]|另計|自[付理繳]|自行|獨立|\d\s*(?:元|塊|/)|[$]\s*\d|每人|包含|[台臺]水[台臺]電|[台臺]電[台臺]水"
SUPPLY = {"electric_fee": re.compile(r"電費|水電|[台臺]水?電(?!大樓|站|公司|宿舍|視|北|南|總)|獨立(?:分?電)[表錶]"),
          "water_fee": re.compile(r"水費|水電|[台臺]電?水(?!準)")}
OTHER = re.compile(r"維修|修繕|全新|全室|重拉|管線|設備|公共|公用|公設|公電|結算|代繳|繳費方便|水電行|捷運")


def written(f):
    """欄位沒填、描述有寫的水費和電費：{欄位: 房東的原文}。"""
    out, text = {}, risk.normalize(f"{f.get('title') or ''}\n{f.get('description') or ''}")
    for key, pattern in SUPPLY.items():
        if f.get(key) or {"electric_fee": "電費", "water_fee": "水費"}[key] in (f.get("rent_includes") or ""):
            continue
        quotes = ["租金已含" if included(text) else ""]
        if key == "electric_fee":
            quotes.append(risk.electric_price(text)[1])
        quotes += [q for m in pattern.finditer(text) if (q := risk.clause_at(text, m.start(), m.end())) and re.search(HOW, q) and not OTHER.search(q)]
        if quote := next((q for q in quotes if q), ""):
            out[key] = re.sub(r"^(?:[^\w【\[(]+|\d{1,2}[.:]\s*(?=\D))+", "", quote)
    return out


def water_amount(quote):
    """「水費每人100元」「台水1人100元」裡的金額，和 fixed 一樣的格式。"""
    m = re.search(r"水費?[】\]\s:]*(.*)", quote or "")
    return fixed(re.sub(r"(?:1|一|毎)\s*人", "每人", re.sub(r"[^\w/$]", "", m[1]))) if m and not re.search(r"水電|瓦斯|管理|補貼|網路", quote) else None


# monthly() 沒有另外設定時的用量
USUAL = dict(normal=NORMAL, summer=SUMMER, people=1, extra=0, tap=TAP, days=0, fare=FARE, wash=0)


KEYS = ("kwh", "hot", "tap", "share", "days", "fare", "wash", "extra")          # 費用試算在網址上的參數


def basis(s):
    """每月總支出用什麼算的：人數和用量一定寫，其他有填才寫。"""
    extra = [f"每週通勤 {s['days']} 天、每天 {s['fare']:,} 元"] * bool(s["days"]) + [f"自助洗衣每月 {s['wash']} 次"] * bool(s["wash"]) + [f"其他費用每月 {s['extra']:,} 元"] * bool(s["extra"])
    who = f"整層住家 {s['people']} 人合租（顯示每人金額），其他房型 1 人" if s["people"] > 1 else "1 人"
    return "；".join([who, f"{'每人' if s['people'] > 1 else ''}每月用電平常 {s['normal']} 度、夏天 {s['summer']} 度，用水 {s['tap']} 度", *extra])


def told(s):
    """使用者改過哪些設定，寫成一句話；都和預設一樣是空字串。"""
    parts = [("people", f"整層住家 {s['people']} 人合租"), ("normal", f"平常每月用電 {s['normal']} 度"), ("summer", f"夏天每月用電 {s['summer']} 度"), ("tap", f"每月用水 {s['tap']} 度"),
             ("days", f"每週通勤 {s['days']} 天、每天 {s['fare']:,} 元"), ("wash", f"每月自助洗衣 {s['wash']} 次"), ("extra", f"其他費用每月 {s['extra']:,} 元")]
    return "、".join(text for key, text in parts if s[key] != USUAL[key])


def bill(kwh, hot):
    """一戶一個月用這麼多度的電費。"""
    total, start = 0, 0
    for limit, normal, summer in TIERS:
        if kwh <= start:
            break
        total += (min(kwh, limit) - start) * (summer if hot else normal)
        start = limit
    return total


def included(text):
    """描述寫租金已含水電時，回傳原文。"""
    for m in INCLUDES.finditer(text):
        quote = risk.clause_at(text, m.start(), m.end()) or m[0]
        if not NOT_REALLY.search(quote):
            return quote
    return ""


def fixed(value):
    """「100元/月」「每人200元/月」→ (金額, 是不是每人)。看不出固定金額回傳 None。"""
    s = unicodedata.normalize("NFKC", str(value or "")).replace(",", "").strip()
    if re.search(r"度|期|2個月|兩個月|能源|水電|電費", s):
        return None
    m = re.fullmatch(r"\D{0,8}?(\d{2,4})\s*元?\s*(?:/\s*(?:月|人)){0,2}(?:每人每月|/月/人)?", s)
    return (float(m[1]), "人" in s) if m and 50 <= float(m[1]) <= 3000 else None


def pasted(text, rent, kind=None):
    """把貼上的描述整理成試算用的欄位，只讀明確寫出金額的水費和管理費。"""
    text = risk.normalize(text)
    f = {"rent": rent, "kind": kind, "title": "", "description": text}
    if m := re.search(r"水費\s*[:]?\s*(?:每?人?每?月|一個月|固定)?\s*(\d{2,4})\s*(?:元|塊)?(?!\d|\s*度)(?:\s*/\s*(人))?", text):
        f["water_fee"] = f"{m[1]}元/{m[2] or '月'}"
    if re.search(r"(?:免|無|含|包)(?:收)?管理費|管理費\s*[:]?\s*(?:已含|內含|包含|免|無|0元)", text):
        f["management_monthly"] = 0.0
    elif m := re.search(r"管理費\s*[:]?\s*(?:每?月|一個月)?\s*(\d{1,2},\d{3}|\d{3,5})(?!\d|\s*/\s*坪|元?\s*/\s*坪)", text):
        f["management_monthly"] = float(m[1].replace(",", ""))
    if re.search(r"[含附有](?:第四台|水)?[、/和及]?(?:網路|wifi)|免費(?:網路|wifi)", text, re.I):
        f["has_internet"] = 1
    return f


def electricity(f, text, normal, summer, people):
    """回傳 (平常, 夏天, 依據, 種類)。"""
    field = f.get("electric_fee")
    price = parse_electric(field) or f.get("electric_per_kwh")
    if not price or price < 2:                  # 一度 1 元多半是亂填
        price, _ = risk.electric_price(text)
    if price:
        return normal * price, summer * price, f"每度 {price:g} 元", SURE
    if amount := fixed(field):
        each = amount[0] if amount[1] else amount[0] / people
        return each, each, f"固定 {amount[0]:,.0f} 元", SURE
    shared = f.get("kind") in roommates.SHARED
    size = HOUSEHOLD if shared else people
    costs = [bill(k * size, hot) / size for k, hot in ((normal, False), (summer, True))]
    quote = "" if field else included(text)
    if "電費" in (f.get("rent_includes") or "") or quote:
        if COOLING.search(text):
            return 0, max(0, costs[1] - costs[0]), "租金已含，冷氣用電另計", GUESS
        return 0, 0, "租金已含", SURE
    if field:
        return *costs, "依台電帳單計費", GUESS
    quote = written(f).get("electric_fee")
    return *costs, f"刊登寫「{quote}」，暫依台電電價估算" if quote else "未提供計費方式，暫依台電電價估算", GUESS


def water(f, text, people, tap=TAP):
    if "水費" in (f.get("rent_includes") or "") or re.search(r"包含|包括|^含", f.get("water_fee") or "") or (not f.get("water_fee") and included(text)):
        return 0, "已包含在租金或其他費用中", SURE
    if amount := fixed(f.get("water_fee")):
        return amount[0] if amount[1] else amount[0] / people, f"{f['water_fee']}", SURE
    quote = "" if f.get("water_fee") else written(f).get("water_fee")
    if amount := water_amount(quote):
        return amount[0] if amount[1] else amount[0] / people, f"刊登寫「{quote}」", SURE
    return (WATER, "依一人用水量估算", GUESS) if tap == TAP else (max(0, WATER + (tap - TAP) * TAP_PRICE), f"依每月 {tap} 度估算", GUESS)


def monthly(f, normal=NORMAL, summer=SUMMER, people=1, extra=0, tap=TAP, days=0, fare=FARE, wash=0):
    """每個人每月的支出。people：整層住家幾個人一起分，其他房型固定是 1。tap：每月用水度數；days、fare：每週通勤幾天、一天多少錢；wash：每月洗幾次衣服。"""
    people = max(1, people) if f.get("kind") == "整層住家" else 1
    text = risk.normalize(f"{f.get('title') or ''}\n{f.get('description') or ''}")
    has = f.get("rent_includes") or ""
    lines, silent = [], []

    def add(name, amount, basis, kind, hot=None):
        lines.append({"name": name, "normal": amount, "summer": amount if hot is None else hot, "basis": basis, "kind": kind})

    split = f"{f['rent']:,.0f} 元，由 {people} 人分攤" if people > 1 else ""
    add("租金", f["rent"] / people, split, SURE)
    fee = f.get("management_monthly")
    if "管理費" in has or fee == 0:
        add("管理費", 0, "租金已含" if "管理費" in has else "免付", SURE)
    elif fee:
        add("管理費", fee / people, f"{fee:,.0f} 元，由 {people} 人分攤" if people > 1 else "", SURE)
    else:
        silent.append("管理費")
    normal_cost, hot_cost, basis, kind = electricity(f, text, normal, summer, people)
    add("電費", normal_cost, basis, kind, hot_cost)
    add("水費", *water(f, text, people, tap))
    if "網路" in has:
        add("網路", 0, "租金已含", SURE)
    elif f.get("has_internet") == 1:
        add("網路", 0, "刊登資訊顯示附網路", SURE)
    else:
        size = HOUSEHOLD if f.get("kind") in roommates.SHARED else people
        add("網路", INTERNET / size, f"未提供金額，暫以每戶 {INTERNET} 元估算" + (f"，由 {size} 人分攤" if size > 1 else ""), GUESS)
    if "瓦斯" in has:
        add("瓦斯", 0, "租金已含", SURE)
    elif f.get("has_gas") == 1:
        add("瓦斯", GAS, "依一人沐浴及簡單開伙的用量估算", GUESS)
    if days and fare:
        add("通勤", days * fare * WEEKS, f"每週 {days} 天，每天 {fare} 元", MINE)
    if wash:
        add("洗衣", wash * WASH, f"每月 {wash} 次，每次以 {WASH} 元估算", GUESS)
    if extra:
        add("其他費用", extra, "依你填寫的金額計算", MINE)
    low, high = (sum(x[k] for x in lines) for k in ("normal", "summer"))
    average = (low * (12 - HOT_MONTHS) + high * HOT_MONTHS) / 12
    return {"lines": lines, "silent": silent, "normal": low, "summer": high, "average": average, "year": average * 12, "people": people, "grant": grant(f, people)}


def grant(f, people=1):
    """領得到租補的話，每月最多再少多少。幾個人合租時怎麼領要另外算，不列。"""
    if people > 1 or f.get("subsidy") != subsidy.YES or f.get("city") not in subsidy.INCOME:
        return 0
    return subsidy.student_amount(f["city"], f["district"]) if subsidy.notice(f)["after"] else 0


def move_in(f, people=1):
    """簽約到搬進去要準備的錢：第一個月租金、押金、服務費。押金退租時會還。"""
    people = max(1, people) if f.get("kind") == "整層住家" else 1
    rent, share = f["rent"], lambda x: x / people
    lines, silent = [("首月租金", share(rent), "", SURE)], []
    if f.get("deposit_amount"):
        lines.append(("押金", share(f["deposit_amount"]), f"{f['deposit']}，退租時依租約結算退還", SURE))
    else:
        lines.append(("押金", share(rent * DEPOSIT_LIMIT), f"未列金額，暫以 {DEPOSIT_LIMIT} 個月租金估算，退租時依租約結算退還", GUESS))
    fee, said = f.get("service_fee_amount"), f.get("service_fee") or ""
    if fee is not None:
        lines.append(("仲介服務費", share(fee), "不收" if fee == 0 else f.get("service_fee") if "個月" in said else "", SURE))
    elif said:
        lines.append(("仲介服務費", share(rent / 2), "未列收費金額，暫以半個月租金估算", GUESS))
    else:
        silent.append("仲介服務費")
    return {"lines": lines, "silent": silent, "total": sum(x[1] for x in lines)}
