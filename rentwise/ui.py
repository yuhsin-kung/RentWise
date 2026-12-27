"""畫面元件：把資料變成 HTML。房東寫的文字一律先跳脫，避免內容被當成網頁程式執行。"""

import math
import re
from base64 import b64encode
from datetime import datetime, timedelta, timezone
from html import escape
from urllib.parse import urlencode

from rentwise import costs, explain, location, paths, predict, risk, roommates, store, subsidy
from rentwise.paths import ROOT
from rentwise.social_housing import CONFIRMED, POSSIBLE
from rentwise.walk import SPEED

CSS_FILE = ROOT / "assets" / "style.css"
LOGO_FILE = ROOT / "assets" / "logo" / "logo-horizontal.svg"
ICON_FILE = ROOT / "assets" / "logo" / "favicon-64.png"
MARK_FILE = ROOT / "assets" / "logo" / "mark.svg"
TAIPEI = timezone(timedelta(hours=8))      # 公開網站的主機在國外，時間要固定用台灣的
TIME = "%Y/%m/%d %H:%M"
STALE_HOURS = 24    # 房源多久沒更新就提醒
SPAN = .45          # 行情尺左右兩端各代表離預估多遠
SYMBOLS = re.compile("[\u2190-\u21ff\u2300-\u23ff\u2460-\u27bf\u2900-\u297f\u2b00-\u2bff\ufe0e\ufe0f\u200d\U0001f000-\U0001faff]+")


SITE = [(" 591 刊登", "刊登"), ("591 刊登", "刊登"), ("591 欄位", "刊登欄位"), ("591 標示", "刊登標示"), (" 591 ", "刊登資訊")]


def words(text):
    """示範版的房源不是來自 591，畫面上不提。"""
    for old, new in SITE if paths.FAKE else ():
        text = text.replace(old, new)
    return text


def e(value):
    return escape(words(str(value)), quote=True)


def number(value):
    return f"{value:,.0f}"


def title_of(f):
    """房東的標題：遮掉電話，拿掉表情符號和連續驚嘆號。"""
    text = SYMBOLS.sub(" ", risk.mask(f["title"]))
    text = re.sub(r"([!！?？~～★☆*])[!！?？~～★☆*]+", r"\1", text)
    return " ".join(text.split()) or f["kind"]


def ping_text(ping):
    return "坪數未提供" if ping is None else f"{ping:.1f}".rstrip("0").rstrip(".") + " 坪"


def floor_text(f):
    if f.get("is_rooftop_addition") == 1:
        return "頂樓加蓋"
    if f.get("is_basement") == 1:
        return "地下室"
    if not f.get("floor_no"):
        return f"樓層 {f['floor']}" if f.get("floor") else "樓層未提供"
    return f"{f['floor_no']:.0f} 樓" + (f"／共 {f['total_floor']:.0f} 樓" if f.get("total_floor") else "")


def walk_text(f, exit_no=False):
    if not f.get("walk_station") or f.get("walk_m") is None:
        return location.WRONG if f.get("misplaced") else "無法估算與捷運站的距離"
    station = f["walk_station"] if f["walk_station"].endswith("站") else f["walk_station"] + "站"
    minutes = max(1, round(f["walk_m"] / SPEED))
    if minutes > 30:
        return f"距離{station} {f['walk_m'] / 1000:.1f} 公里"
    way = f" {f['walk_exit']} 號出口" if exit_no and f.get("walk_exit") else ""
    return f"步行至{station}{way}約 {minutes} 分鐘"


def commute_text(f):
    """到選定的學校或捷運站大約多久。"""
    if f.get("commute") is None:
        return ""
    how = "步行" if f["commute_how"] == "步行" else f"搭{f['commute_how']}"
    if f["commute"] > 120:
        return f"到{f['commute_to']}超過 2 小時"
    return f"到{f['commute_to']}約 {f['commute']:.0f} 分鐘（{how}）"


def link(params, **changes):
    """在目前的網址參數上增減，讓搜尋條件一路帶著走。params 的值是清單。"""
    merged = {k: v for k, v in params.items() if k not in changes}
    merged.update({k: [v] for k, v in changes.items() if v is not None})
    return "?" + urlencode(merged, doseq=True)


def without(params, key, value):
    """拿掉一個搜尋條件後的網址。"""
    left = {**params, key: [v for v in params.get(key, []) if v != value]}
    return "?" + urlencode(left, doseq=True)


def verdict(f, rating):
    """一句話說開價和行情差多少，差距算到預估範圍的邊緣。回傳 (顏色, 文字)。"""
    low, high = f.get("rent_low"), f.get("rent_high")
    if rating == predict.SOCIAL:
        return "none", rating
    if f.get("after_subsidy"):
        return "none", "開價已扣除補助，暫不與一般行情比較"
    if rating == predict.UNKNOWN or None in (low, high):
        return "none", predict.UNKNOWN
    gap = low - f["rent"] if f["rent"] < low else f["rent"] - high
    if gap <= 0:
        return "ok", "在行情範圍內"
    amount = f"約 {number(round(gap, -2))} 元" if gap >= 100 else "不到 100 元"
    return ("low", f"低於行情{amount}") if f["rent"] < low else ("over", f"高於行情{amount}")


def verdict_line(f, rating):
    tone, text = verdict(f, rating)
    return f'<p class="verdict {tone}">{e(text)}</p>'


def percent_text(gap):
    """和預估中間值差幾 %。"""
    return "和預估的中間值相同" if abs(gap) < .005 else f"較預估租金中位數{'高' if gap > 0 else '低'} {abs(gap) * 100:.0f}%"


def ruler(f, rating):
    """行情尺：三段分別是低於、符合、高於預估行情，圓點是這間的開價。"""
    tone, _ = verdict(f, rating)
    low, high, predicted = f.get("rent_low"), f.get("rent_high"), f.get("predicted_rent")
    if tone == "none" or predicted is None:
        return f'<div class="ruler">{verdict_line(f, rating)}</div>'
    at = lambda rent: min(98.5, max(1.5, (rent / predicted - 1 + SPAN) / (2 * SPAN) * 100))
    here, a, b = at(f["rent"]), at(low), at(high)
    side = "start" if here < 12 else "end" if here > 88 else "mid"
    return (f'<div class="ruler {tone}">{verdict_line(f, rating)}<dl class="range"><div><dt>行情區間</dt><dd>{number(low)}～{number(high)} 元</dd><dd>條件相近的房源，多半開在這個範圍</dd></div>'
            f'<div><dt>預估的中間值</dt><dd>{number(predicted)} 元</dd><dd>這間的開價{percent_text(f["rent"] / predicted - 1)}</dd></div></dl>'
            f'<div class="track"><b class="{side}" style="left:{here:.1f}%">{number(f["rent"])} 元</b><i class="low" style="left:0;width:{a:.1f}%"></i>'
            f'<i class="mid" style="left:{a:.1f}%;width:{b - a:.1f}%"></i><i class="high" style="left:{b:.1f}%;width:{100 - b:.1f}%"></i>'
            f'<s style="left:{at(predicted):.1f}%" title="預估的中間值"></s><u style="left:{here:.1f}%"></u><span style="left:{a:.1f}%">{number(low)}</span><span style="left:{b:.1f}%">{number(high)}</span></div>'
            '<p class="ends"><span>低於行情</span><span>高於行情</span></p></div>')


def subsidy_mark(f):
    """卡片上固定同一個位置，一眼看得出能不能租補。"""
    text = f.get("subsidy") or subsidy.UNKNOWN
    tone = "yes" if text == subsidy.YES else "none" if text == subsidy.UNKNOWN else "no"
    return f'<span class="subsidy {tone}">{e(text)}</span>'


SUBSIDY_TITLE = {subsidy.YES: "可以申請", subsidy.NO: "不能申請", subsidy.UNKNOWN: "刊登內容未提及", subsidy.ROOFTOP: "頂樓加蓋可能不符合申請資格",
                 subsidy.MIXED: "刊登資訊前後不一致", subsidy.ASK: "需另行洽談"}


def subsidy_brief(f, info):
    """價格卡片裡的租補：緊接在租金下面，先說能不能申請，再說差多少錢。"""
    status, most = info["status"], number(info["most"])
    tone = "yes" if status == subsidy.YES else "none" if status == subsidy.UNKNOWN else "no"
    if f.get("after_subsidy"):
        text = "開價已扣除補助，若未取得補助，實際支出會更高"
    elif f.get("social_housing") == CONFIRMED:
        text = "社會住宅租金補助與租金補貼不得同時領取"
    elif info["after"]:
        text = f"符合資格的學生每月最高可領 {most} 元"
    elif status == subsidy.YES:
        text = f"符合資格的學生每月最高可領 {most} 元"
    elif status in (subsidy.UNKNOWN, subsidy.ASK, subsidy.MIXED):
        text = f"若符合資格，每月最高可領 {most} 元"
    else:
        text = "查看原因與相關規定"
    return f'<a class="aid {tone}" href="#at-subsidy"><strong>租金補貼：{SUBSIDY_TITLE[status]}</strong><span>{text}</span></a>'


def jump(parts):
    """詳細頁很長，先列出有哪些段落，按了直接跳過去。"""
    return '<nav class="jump" aria-label="這一頁的內容">' + "".join(f'<a href="#at-{key}">{e(name)}</a>' for key, name in parts) + "</nav>"


def subsidy_box(info):
    """答案自己就要看得懂，不能只寫「可以申請」。"""
    status, most = info["status"], number(info["most"])
    title = {subsidy.YES: "刊登註明可申請租金補貼", subsidy.NO: "刊登註明不可申請租金補貼", subsidy.UNKNOWN: "刊登未說明是否可申請租金補貼", subsidy.ROOFTOP: "頂樓加蓋，多半申請不到租補",
             subsidy.MIXED: "租補的說法前後不一致", subsidy.ASK: "租補要另外和房東談"}[status]
    items = "".join(f"<li>{e(x)}</li>" for x in info["conditions"])
    tone = "" if status in (subsidy.YES, subsidy.UNKNOWN) else " over"
    return (f'<div class="grant"><p class="verdict{tone}">{title}</p><p>單身、未滿 40 歲的學生，每月最多領 <b>{most} 元</b>。</p>{said_by(info["quote"])}<p class="meta">{e(info["text"])}</p>'
            f'<details><summary>申請條件（{len(info["conditions"])} 項）</summary><ul>{items}</ul><p class="meta">{e(info["note"])}　<a href="{e(info["source"])}">115 年度申請書</a></p></details></div>')


def said_by(quote, source="房東寫"):
    """原文依據，一行就好，不另外畫框。"""
    return f'<p class="origin">{source}：「{e(quote)}」</p>' if quote else ""


def mates_line(f):
    """有寫室友才多這一行。"""
    known = (f.get("roommates") or roommates.UNKNOWN) != roommates.UNKNOWN
    return f'<p>室友：{e(f["roommates_text"])}</p>' if known else ""


def mates_box(info, bills=True):
    """bills=False：水電怎麼分已經列在費用和條件裡，不再重複。"""
    known = info["group"] != roommates.UNKNOWN
    text = roommates.short(info)
    title = "刊登未提供現有室友資訊" if not known else f"目前室友 {text}" if info["women"] or info["men"] else text
    people = "".join(said_by(x if len(x) <= 80 else x[:80] + "…") for x in info["quotes"])
    split = said_by(info["bills"]) if bills else ""
    return (f'<div class="grant"><p class="verdict">{e(title)}</p>{people}{split}'
            '<details><summary>合租前的確認事項</summary><ul><li>目前的居住人數及近期是否有人預計搬離。</li><li>室友搬離後的水電費分攤方式。</li>'
            '<li>建議以書面約定清潔分工、訪客留宿規定及安靜時段。</li></ul></details></div>')


def amount(value):
    """試算的金額取到十元，免得看起來像精準的帳單。"""
    return number(round(value, -1))


KINDS = {costs.SURE: ("sure", "刊登"), costs.GUESS: ("guess", "估算"), costs.MINE: ("mine", "自填")}


def came_from(lines):
    """每月支出裡，多少是刊登寫的、多少是估的。"""
    total = lambda kind: sum(x["normal"] * 8 + x["summer"] * 4 for x in lines if x["kind"] == kind) / 12
    parts = [f"{amount(total(kind))} 元{text}" for kind, text in ((costs.SURE, "為刊登列明的費用"), (costs.GUESS, "為系統估算的費用"), (costs.MINE, "為自行填寫的費用")) if round(total(kind), -1)]
    return f'<p class="meta">其中 {"，".join(parts)}。</p>'


def cost_lines(lines):
    out = ""
    for name, value, basis, kind, hot in lines:
        tag = f'<b class="{KINDS[kind][0]}">{KINDS[kind][1]}</b>'
        more = f"<small>夏天 {amount(hot)}</small>" if hot is not None and round(hot, -1) != round(value, -1) else ""
        out += f'<li><span>{e(name)}</span><span>{tag}{e(basis)}</span><strong>{amount(value)} 元{more}</strong></li>'
    return f'<ul class="bill">{out}</ul>'


def budget_note(month, budget):
    """設定過預算才提醒。budget 是 None 就不寫。"""
    if budget is None:
        return ""
    gap = round(month["average"], -1) - budget
    return f'<p class="warn">每月預算為 {number(budget)} 元，預估支出超出 {number(gap)} 元。</p>' if gap > 0 else f'<p class="within">每月支出未超過預算 {number(budget)} 元。</p>'


def pie(lines):
    """每月支出圓餅圖，旁邊寫金額和占比。"""
    parts = [(i, name, v) for i, (name, v) in enumerate(spending(lines)) if round(v, -1)]
    total, start, turns, rows = sum(v for *_, v in parts), 0, [], ""
    if not total:
        return ""
    for i, name, v in parts:
        end = start + v / total * 100
        turns.append(f"var(--c{i}) {start:.1f}% {end:.1f}%")
        rows += f'<li><i class="p{i}"></i><span>{e(name)}</span><b>{amount(v)} 元</b><small>{v / total * 100:.0f}%</small></li>'
        start = end
    return f'<div class="pie"><i style="background:conic-gradient({",".join(turns)})"></i><ul>{rows}</ul></div>'


def cost_box(f, month, start, budget=None):
    each = "每人" if month["people"] > 1 else ""
    after = f'<p class="after">若領取全額租補，每月可少付 {number(month["grant"])} 元，預估支出約為 <b>{amount(month["average"] - month["grant"])} 元</b>。</p>' if month["grant"] else ""
    if month["people"] > 1 and f.get("subsidy") == subsidy.YES:
        after = '<p class="after">刊登註明可申請租金補貼。合租者須個別計算補貼金額，本次試算尚未扣除補貼。</p>'
    cut = '<p class="warn">開價已扣除補助。若未取得補助，實際租金會更高。</p>' if f.get("after_subsidy") else ""
    unknown = lambda names: f'<p class="meta">刊登內容未列出{e("、".join(names))}，本次試算尚未計入。建議簽約前確認金額。</p>' if names else ""
    lines = cost_lines([(x["name"], x["normal"], x["basis"], x["kind"], x["summer"]) for x in month["lines"]])
    return (f'<div class="cost"><p class="total">{each}每月約 {amount(month["average"])} 元</p>{budget_note(month, budget)}'
            f'<p class="meta">平時每月約 {amount(month["normal"])} 元，夏季（6～9 月）每月約 {amount(month["summer"])} 元，全年約 {amount(month["year"])} 元。</p>{pie(month["lines"])}{came_from(month["lines"])}{after}{cut}'
            f'<details><summary>費用計算明細</summary>{lines}{unknown(month["silent"])}<p class="meta">「刊登」代表房源已列明的費用，「估算」代表依一般用量推算的金額。實際費用以帳單為準。電費依台電 114 年 10 月起的<a href="{costs.SOURCE}">住宅電價</a>試算。</p></details>'
            f'<details><summary>搬進去第一個月，{each}要準備約 {amount(start["total"])} 元</summary>{cost_lines([(*x, None) for x in start["lines"]])}{unknown(start["silent"])}</details></div>')


def badge(f):
    text = {CONFIRMED: "社會住宅，承租須符合資格", POSSIBLE: POSSIBLE}.get(f.get("social_housing"))
    return f'<span class="badge">{text}</span>' if text else ""


def photo(listing, size, css=""):
    urls = store.photos(listing, size)
    if not urls:
        return f'<div class="photo empty {css}">暫無照片</div>'
    return f'<div class="photo {css}"><img src="{e(urls[0])}" alt="{e(title_of(listing))}" loading="lazy"></div>'


def heart(f, saved):
    return f'<button class="heart" type="button" data-act="save:{f["id"]}" aria-pressed="{"true" if saved else "false"}" aria-label="收藏這間"></button>'


PARTS = [("租金", ("租金",)), ("管理費", ("管理費",)), ("水電、瓦斯、網路", ("電費", "水費", "瓦斯", "網路")), ("通勤、洗衣和其他", ("通勤", "洗衣", "其他費用"))]


PAGES = [("", "房源搜尋", "找房"), ("match", "個人推薦", "推薦"), ("check", "租屋避雷", "避雷"), ("market", "租屋行情", "行情"), ("saved", "我的收藏", "收藏")]          # 最後是很窄的手機用的短名


def nav(total, here, links):
    """右上角的入口。here 是目前在哪一頁，詳細頁是 None。links：{頁面: 網址}，已經帶著搜尋條件。"""
    current = ' aria-current="page"'
    items = "".join(f'<a href="{e(links[key])}"{current if here == key else ""} data-short="{short}" aria-label="{name}"><span>{name}</span>{f"<b>{total}</b>" if key == "saved" and total else ""}</a>' for key, name, short in PAGES)
    return f'<nav class="nav{" public" if paths.DEMO else ""}" aria-label="主要功能">{items}</nav>'


def cost_brief(month):
    """貼上描述時的簡短試算。"""
    lines = cost_lines([(x["name"], x["normal"], x["basis"], x["kind"], x["summer"]) for x in month["lines"]])
    silent = f'<p class="meta">描述未提及{e("、".join(month["silent"]))}，尚未計入。</p>' if month["silent"] else ""
    return (f'<div class="cost"><p class="total">每月約 {amount(month["average"])} 元</p><p class="meta">夏季（6～9 月）每月約 {amount(month["summer"])} 元，全年約 {amount(month["year"])} 元。</p>'
            f'{lines}{silent}</div>')


def against_market(rent, place, s):
    if not s:
        return note(f"{place}的房源較少，暫時無法比較行情。")
    side = "低於多數房源，付款前請先實地看房並核對出租人身分" if rent < s["low"] else "高於多數房源，建議比較其他相似房源" if rent > s["high"] else "落在常見範圍內"
    return lead(f"{place}的開價多半在 {number(s['low'])}～{number(s['high'])} 元，中位數為 {number(s['middle'])} 元。這間的租金{side}。")


def spending(lines):
    """每月平均花在哪幾類。回傳 [(名稱, 金額)]，順序和 PARTS 一樣。"""
    return [(name, sum(x["normal"] * 8 + x["summer"] * 4 for x in lines if x["name"] in members) / 12) for name, members in PARTS]


def share_bar(lines, top=None):
    """每月支出由哪些錢組成。top 是比較時最貴的那間，讓長度可以互相比。"""
    parts = spending(lines)
    total = sum(v for _, v in parts)
    if not total:
        return ""
    blocks = "".join(f'<i class="p{i}" style="flex:{v:.0f}" title="{e(name)} {amount(v)} 元，占 {v / total * 100:.0f}%"></i>' for i, (name, v) in enumerate(parts) if round(v, -1))
    said = "、".join(f"{name} {amount(v)} 元" for name, v in parts if round(v, -1))
    return f'<div class="share" role="img" aria-label="{e(said)}" style="width:{total / (top or total) * 100:.1f}%">{blocks}</div>'


def share_key(months):
    """顏色說明，只列有用到的。"""
    used = [i for i, (_, members) in enumerate(PARTS) if any(round(x["summer"], -1) for m in months for x in m["lines"] if x["name"] in members)]
    return '<p class="key">' + "".join(f'<span><i class="p{i}"></i>{e(PARTS[i][0])}</span>' for i in used) + "</p>"


def kinds(rows, chosen):
    """四種房型的比較表。"""
    body = "".join(f'<tr{" class=on" if r["kind"] == chosen else ""}><th scope="row">{e(r["kind"])}</th><td><b>{number(r["middle"])}</b></td><td>{number(r["low"])}～{number(r["high"])}</td>'
                   f'<td class="spare">{r["ping"]:g} 坪</td><td class="spare">{r["total"]:,}</td></tr>' for r in rows)
    return ('<div class="scores"><table class="kinds"><thead><tr><th scope="col">房型</th><th scope="col">租金中位數</th><th scope="col">多半落在</th><th scope="col" class="spare">常見坪數</th><th scope="col" class="spare">房源數</th></tr></thead>'
            f'<tbody>{body}</tbody></table></div>')


def market_numbers(s):
    """市場概況：五個數字排成一列。"""
    items = [("租金中位數", number(round(s["middle"], -2)), "元"), ("平均月租金", number(round(s["mean"], -2)), "元"), ("平均每坪租金", number(round(s["each_ping"], -1)), "元"), ("平均坪數", f'{s["ping"]:.1f}', "坪"), ("房源總數", number(s["total"]), "間")]
    return '<div class="figures">' + "".join(f"<p>{a}<b>{b}<small>{c}</small></b></p>" for a, b, c in items) + "</div>"


def market_details(s):
    """企劃書列的統計方法，每一項都用白話說明。"""
    hundred = lambda v: number(round(v, -2))
    link = lambda v: "資料不夠" if v is None else f"{v:.2f}".replace("-", "−")
    low = f'，或低於 {hundred(s["low_line"])} 元' if s["least"] < s["low_line"] else ""
    rows = [("最低和最高", f'{number(s["least"])}～{number(s["most"])} 元', "目前刊登裡最便宜和最貴的一間"), ("標準差", f'{hundred(s["deviation"])} 元', "數字越大，代表各間租金差越多"),
            ("四分位數", f'{hundred(s["low"])}、{hundred(s["middle"])}、{hundred(s["high"])} 元', "由便宜排到貴，排在四分之一、一半、四分之三的租金"), ("四分位距", f'{hundred(s["high"] - s["low"])} 元', "中間一半的房源，最貴和最便宜差多少"),
            ("離群值", f'{len(s["odd"]):,} 間', f'租金明顯偏高或偏低的房源。本次範圍為高於 {hundred(s["high_line"])} 元{low}'), ("相關係數", f'坪數 {link(s["by_ping"])}、捷運距離 {link(s["by_walk"])}', "數值越接近 1 或 −1，與租金的線性關係越強。接近 0 代表線性關係較弱")]
    return '<dl class="meaning">' + "".join(f"<div><dt>{a}</dt><dd>{b}<small>{c}</small></dd></div>" for a, b, c in rows) + "</dl>"


BOX_KEY = '<p class="boxkey"><i><u></u></i><span>色塊涵蓋中間 50% 的房源租金，深色線代表中位數，圓點代表離群值</span></p>'


def plain_table(heads, rows):
    head = "".join(f'<th scope="col">{e(x)}</th>' for x in heads)
    body = "".join(f'<tr><th scope="row">{e(r[0])}</th>{"".join(f"<td>{e(x)}</td>" for x in r[1:])}</tr>' for r in rows)
    return f'<div class="scores"><table><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table></div>'


def lead(text, after=""):
    return f'<p class="lead">{e(text)}{after}</p>'


def said_top(ranked, said, fill, names=None):
    """AI 寫的開場，和使用者補充的需求。"""
    top = f"<p>{fill(said['opening'])}</p>" if said and said["opening"] else ""
    if said and (said["need"] or said["unknown"]):
        rows = "".join(f'<tr><th scope="row">{e(k)}</th>{"".join(f"<td>{e(v)}</td>" for v in values)}</tr>' for k, values in said["need"])
        heads = "".join(f'<th scope="col">{e(x)}</th>' for x in (names or [f"第 {i} 名" for i in range(1, min(4, len(ranked)) + 1)]))
        table = f'<div class="scores"><table><thead><tr><th scope="col"></th>{heads}</tr></thead><tbody>{rows}</tbody></table></div>' if rows else ""
        unknown = f'<p>{"其他細節" if rows else "您提出的需求"}尚無相關資訊，建議於看房時確認。</p>' if said["unknown"] else ""
        top += f"<h3>其他租屋需求</h3>{table}{unknown}"
    if top:
        top = f'<div class="said">{top}<p class="meta">推薦理由由 AI 撰寫，數字、開伙規定、寵物限制與設備均已核對。表格直接引用房源資料。</p></div>'
    return top


def place_codes(text, names=None):
    """AI 用 A、B、C、D 稱呼房源，換成畫面上的名字；沒給名字就寫第幾名。"""
    def name(m):
        i = "ABCD".index(m[1])
        return e(names[i]) if names and i < len(names) else f"第 {i + 1} 名{'的房源' if m[2] else ''}"
    return re.sub(r"(?:房源)?\s*(?<![A-Za-z])([A-D])(?![A-Za-z])\s*(房源)?", name, e(text))


def said_box(ranked, said, params, reasons, labels):
    """個人推薦下面的理由：一間一格，照片、理由、雷達圖放在一起，不用上下對照。labels：{項目: 畫面上的名稱}。"""
    fill, items = place_codes, ""
    for i, (x, (good, watch)) in enumerate(zip(ranked, reasons)):
        f, own = x["home"], said and said["homes"].get("ABCD"[i:i + 1])
        why = f"<p>{fill(own)}</p>" if own else "<ul>" + "".join(f"<li>{'空間 ' if t[:1].isdigit() else ''}{e(t)}</li>" for t in good.rstrip("。").split("；")) + "</ul>"
        items += (f'<li><a class="twho" href="{e(link(params, id=f["id"]))}">{photo(f, "400x300")}<span><small>第 {i + 1} 名</small><b>{e(title_of(f))}</b></span></a>'
                  f'<div class="twhy">{why}{f"<p class=watch><b>建議優先確認</b>{e(watch.replace('請留意：', ''))}</p>" if watch else ""}</div>{radar({name: x["scores"][k] for k, name in labels.items()})}</li>')
    return f'{said_top(ranked, said, fill)}<ol class="told">{items}</ol>'


def level_mark(x):
    """超出預算多少；三成以上另外說明為什麼排在後面。"""
    if not x.get("over"):
        return ""
    return f'<p class="level{" far" if x["far"] else ""}">{e(x["over"])}{"，不列為優先推薦" if x["far"] else ""}</p>'


def over_budget(gap, href):
    """每一間都超出預算時，最少超出多少，再給下一步。"""
    return (f'<div class="tight"><h3>超出最少的一間，每月也多 {number(gap)} 元</h3>'
            f'<a class="go" href="{e(href)}">尋找預算內房源</a></div>')


def radar(scores):
    """一張雷達圖，越往外分數越高。scores：{項目: 分數}。

    Streamlit 會濾掉網頁裡的 SVG，所以線條做成圖片，文字另外疊上去。
    """
    wide, tall, size, names = 300, 200, 66, list(scores)
    spin = [math.tau * i / len(names) - math.pi / 2 for i in range(len(names))]
    at = lambda angle, r: (wide / 2 + r * math.cos(angle), tall / 2 + 6 + r * math.sin(angle))
    ring = lambda values: " ".join("{:.1f},{:.1f}".format(*at(a, size * v / 100)) for a, v in zip(spin, values))
    grid = "".join(f'<polygon points="{ring([v] * len(names))}" fill="none" stroke="#cbd5df"/>' for v in (50, 100))
    lines = (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {wide} {tall}">{grid}'
             f'<polygon points="{ring(scores.values())}" fill="#2b4f7c" fill-opacity=".2" stroke="#2b4f7c" stroke-width="2" stroke-linejoin="round"/></svg>')
    words = ""
    for angle, (name, score) in zip(spin, scores.items()):
        left, top = at(angle, size + 14)
        side = "mid" if abs(math.cos(angle)) < .2 else "right" if math.cos(angle) > 0 else "left"
        words += f'<span class="{side}" style="left:{left / wide * 100:.1f}%;top:{top / tall * 100:.1f}%">{e(name)} <b>{score}</b></span>'
    said = "、".join(f"{k} {v} 分" for k, v in scores.items())
    return f'<div class="radar"><img alt="{e(said)}" src="data:image/svg+xml;base64,{b64encode(lines.encode()).decode()}">{words}</div>'


def score_table(ranked, weights, labels=None):
    heads = "".join(f'<th scope="col">{e(k)}<small>{w:.0f}%</small></th>' for k, w in zip(labels or weights, weights.values()))
    body = "".join(f'<tr><th scope="row">{i}. {e(title_of(x["home"]))}</th>{"".join(f"<td>{x['scores'][k]}</td>" for k in weights)}<td><b>{x["total"]}</b></td></tr>' for i, x in enumerate(ranked, 1))
    return f'<div class="scores"><table><thead><tr><th scope="col">房源</th>{heads}<th scope="col">總分</th></tr></thead><tbody>{body}</tbody></table></div>'


def changed(f, kept):
    """收藏之後改過價。"""
    gap = f["rent"] - kept["rent"] if kept and kept["rent"] else 0
    return f'<p class="verdict {"over" if gap > 0 else "low"}">收藏後{"漲" if gap > 0 else "降"}了 {number(abs(gap))} 元</p>' if gap else ""


def compare_button(f, on):
    return f'<button type="button" class="add" data-act="compare:{f["id"]}" aria-pressed="{"true" if on else "false"}">{"已加入比較" if on else "加入比較"}</button>'


def day(text):
    """日期只寫月和日，例如 12/19；不是日期就空著。"""
    m = re.match(r"\d{4}-(\d\d)-(\d\d)", str(text or ""))
    return f"{int(m[1])}/{int(m[2])} " if m else ""


def gone(items, alike=None):
    """已經下架的收藏。items：[(編號, 收藏時的資料)]；alike：{編號: 找相似房源的連結}"""
    body = "".join(f'<li><span>{e(" ".join(SYMBOLS.sub(" ", risk.mask(x["title"] or "")).split()) or n)}</span>{f"<span>收藏時 {number(x['rent'])} 元</span>" if x["rent"] else ""}{f"<span>{day(x['saved_at'])}收藏</span>" if day(x["saved_at"]) else ""}'
                   f'{f"""<a href="{e(alike[n])}">找相似房源</a>""" if alike and n in alike else ""}<button type="button" class="out" data-act="save:{n}">取消收藏</button></li>' for n, x in items)
    return f'<div class="gone"><ul>{body}</ul></div>'


def monthly_line(f):
    """卡片上的每月總支出，和詳細頁的試算相同。"""
    if f.get("monthly") is None:
        return '<p class="monthly"><span>每月</span>總支出需另行確認</p>'
    silent = f'<small>未含{e(f["monthly_silent"])}</small>' if f.get("monthly_silent") else ""
    return f'<p class="monthly"><span>每月</span>總支出約 <b>{number(f["monthly"])}</b> 元{"起" if silent else ""}{silent}</p>'


def commute_line(f):
    return f'<p class="commute">{e(commute_text(f))}</p>' if f.get("commute") is not None else '<p class="commute">' + (location.WRONG if f.get("misplaced") else "缺少位置資訊") + '，無法估算通勤</p>' if f.get("commute_to") else ""


def row(f, rating, warnings, href, saved=False, extra=""):
    """搜尋結果的一間。每張卡片同一種資訊都在同一行，方便橫著比。"""
    facts = "・".join(f'<span class="part-of">{e(x)}</span>' for x in (f["kind"], ping_text(f.get("ping")), floor_text(f)))
    more = f"（共 {len(warnings)} 項）" if len(warnings) > 1 else ""
    notes = f'<p class="warn">請留意{e(warnings[0])}{more}</p>' if warnings else ""
    return (f'<div class="cell">{heart(f, saved)}<a class="row" href="{e(href)}">{photo(f, "1000x")}{badge(f)}<p class="rent">{number(f["rent"])}<small>元／月</small>{subsidy_mark(f)}</p>'
            f'{monthly_line(f)}{verdict_line(f, rating)}<p class="facts-line">{facts}</p><p>{e(f["district"])}・{e(walk_text(f))}</p>{commute_line(f)}{mates_line(f)}<h3>{e(title_of(f))}</h3>{notes}</a>{extra}</div>')


CARES = 3          # 地圖旁邊最多列幾件要注意的事


def spots(title, items):
    """地圖旁邊的房源清單。"""
    return f'<div class="spots"><h3>{e(title)}</h3>{"".join(items)}</div>' if items else ""


def spot(f, rating, href, why, saved=False, compared=False, cares=(), opened=False):
    """地圖旁邊的一間。why：離學校或捷運站多久。cares：要注意的事，在地圖上點了這間（opened）才列出來，不然只寫幾件。"""
    ping = f"{f['ping']:.0f} 坪" if f.get("ping") else "坪數未提供"
    listed = "".join(f"<li>{e(x)}</li>" for x in cares[:CARES]) + (f"<li>另有 {len(cares) - CARES} 件，點選查看詳情</li>" if len(cares) > CARES else "")
    return (f'<div class="cell spotbox">{heart(f, saved)}<a class="spot" href="{e(href)}">{photo(f, "400x300")}<div><p class="rent">{number(f["rent"])}<small>元／月</small></p>'
            f'<p class="why">{e(why)}</p><p>{e(f["kind"])}，{e(ping)}</p>{tags(f, rating, 0 if opened else len(cares))}{f'<ul class="cares">{listed}</ul>' if opened and cares else ""}</div></a>{compare_button(f, compared)}</div>')


def spot_bar(total, href):
    """地圖清單最下面固定的一條：比較清單有幾間。"""
    text = f'<span>比較清單共 {total} 間</span>'
    return "" if not total else f'<div class="spotbar">{text}<a href="{e(href)}">查看比較</a></div>' if total > 1 else f'<div class="spotbar">{text}<span>再加入一間房源即可比較</span></div>'


def pick(f, rating, href, saved=False):
    facts = "・".join([ping_text(f.get("ping")), floor_text(f)])
    return (f'<div class="cell">{heart(f, saved)}<a class="pick" href="{e(href)}">{photo(f, "400x300")}<div><p class="rent">{number(f["rent"])}<small>元</small>{subsidy_mark(f)}</p>'
            f'{monthly_line(f)}{verdict_line(f, rating)}<p>{e(facts)}</p><p>{e(commute_text(f) or walk_text(f))}</p>{mates_line(f)}</div></a></div>')


def map_legend(tones):
    """tones：畫面上有哪幾種顏色。"""
    names = [(1, "low", "低於行情"), (0, "ok", "在行情內"), (2, "over", "高於行情"), (3, "unknown", "無法比較")]
    return '<p class="legend">' + "".join(f'<span><i class="{css}"></i>{text}</span>' for tone, css, text in names if tone in tones) + "</p>"


def map_start(params, schools):
    """還沒選地點：先請使用者選一個，地圖才知道要看哪裡。"""
    links = "".join(f'<a href="{e(link(params, to=x))}">{e(text)}</a>' for x, text in schools)
    return (f'<div class="start"><i class="owl"></i><div><h2>查詢地點</h2><p>選擇學校後，地圖會顯示周邊房源的租金。</p><p class="schools">{links}</p>'
            '<p>其他學校、捷運站和行政區，請從上方的搜尋條件選。</p></div></div>')


def tags(f, rating, warnings=0, danger=""):
    """行情和租補：形狀一樣，只換顏色。房東沒寫能不能租補就不顯示。warnings：有幾件事要注意，0 就不顯示。danger：付款前一定要先看到的重大風險。"""
    tone, text = verdict(f, rating)
    said = {"ok": "在行情內", "none": "無法比較行情"}.get(tone, text.replace("約 ", " "))
    if rating == predict.LABELS[0] and tone == "low":         # 便宜太多要先查原因，不用代表划算的綠色
        tone, said = "far", "明顯" + said
    said = "社會住宅" if rating == predict.SOCIAL else "開價已扣補助" if f.get("after_subsidy") else said
    status = f.get("subsidy") or subsidy.UNKNOWN
    aid = "" if status == subsidy.UNKNOWN else '<span class="yes">可租補</span>' if status == subsidy.YES else f'<span>{"租補要再確認" if status in (subsidy.MIXED, subsidy.ASK) else "不可租補"}</span>'
    return f'<p class="tags">{f"<span class=danger>{e(danger)}</span>" if danger else ""}<span class="say {tone}">{e(said)}</span>{aid}{f"<span>{warnings} 件事要注意</span>" if warnings else ""}</p>'


def too_low(rating):
    """開價明顯偏低才提醒。一般便宜的不寫，免得好房源也像有問題。"""
    return '<p class="toolow">開價明顯偏低，請留意額外費用、出租限制及刊登資訊。</p>' if rating == predict.LABELS[0] else ""


def ago(text, now=None):
    """多久以前，例如「35 分鐘前」。看不懂或在未來就空著。"""
    try:
        minutes = ((now or datetime.now(TAIPEI).replace(tzinfo=None)) - datetime.strptime(str(text)[:16], "%Y-%m-%d %H:%M")).total_seconds() / 60
    except ValueError:
        return ""
    return "" if minutes < -5 else f"{max(1, int(minutes))} 分鐘前" if minutes < 60 else f"{int(minutes // 60)} 小時前" if minutes < 48 * 60 else f"{int(minutes // 1440)} 天前"


def fresh(f, now=None):
    """這一間多久以前確認過還在刊登。待確認的提醒先問。"""
    when = "" if paths.FAKE else ago(f.get("last_seen_at"), now)
    if not when:
        return ""
    return (f'<p class="fresh wait">上次確認刊登時間為 {when}，請先確認目前的刊登狀態</p>' if store.state(f) == store.UNCONFIRMED else f'<p class="fresh">{when}確認仍在刊登</p>')


def moves(f):
    """卡片右上角：近期降價、今日新上架，都不是就寫刊登日期。放在同一格，卡片才不會變高。"""
    if f.get("price_drop"):
        return f'<time class="cut">近期降 {number(f["previous_rent"] - f["rent"])} 元</time>'
    if f.get("new_today"):
        return '<time class="new">今日新上架</time>'
    return f"<time>{day(f.get('posted_at'))}刊登</time>" if day(f.get("posted_at")) else ""


def short_title(f):
    """清單上的標題用同一種寫法，方便橫著比；房東寫的完整標題放在詳細頁。"""
    near = f.get("walk_station") and f.get("walk_m") is not None and f["walk_m"] / SPEED <= 15 and not f.get("misplaced")
    return f"{f['district']}｜{f['walk_station'].removesuffix('站')}站附近{f['kind']}" if near else f"{f['district']}｜{f['kind']}"


def spend_line(f, budget=None, full=False):
    """租金下面的每月總支出。設定過預算又超出時，直接寫超出多少。full：正在用總支出找房，連沒算到的費用也寫出來。"""
    if f.get("monthly") is None:
        return '<p class="spend">每月總支出需另行確認</p>'
    silent = f.get("monthly_silent")
    over = f["monthly"] - budget if budget is not None else 0
    return (f'<p class="spend">預估每月總支出 <b>{number(f["monthly"])}</b> 元{"起" if silent else ""}{f"<small>未含{e(silent)}</small>" if silent and full else ""}</p>'
            + (f'<p class="beyond">預估每月超出預算 {number(over)} 元</p>' if over > 0 else ""))


def card(f, rating, href, saved=False, total=False, mates=False, budget=None, compared=False, danger=""):
    """首頁的一間：照片在左、文字在右，只放挑房時先看的。total、mates：正在用每月總支出或室友找房時，才寫得更細。"""
    facts = "".join(f"<span>{e(x)}</span>" for x in (f["kind"], ping_text(f.get("ping")), f.get("layout"), floor_text(f).replace("／共 ", "/").replace(" 樓/", "/")) if x)
    place = f["district"] + re.sub(r"[0-9０-９之\-]+號.*", "", f.get("road") or "")
    return (f'<div class="cell">{heart(f, saved)}<a class="home" href="{e(href)}">{photo(f, "1000x")}{badge(f)}<div><p class="rent">{number(f["rent"])}<small>元／月</small>{moves(f)}</p>'
            f'{spend_line(f, budget, total)}{tags(f, rating, danger=danger)}{too_low(rating)}<h3 title="{e(title_of(f))}">{e(short_title(f))}</h3><p class="line">{facts}</p>'
            f'<p class="hwhere">{e(place)}</p><p class="hwhere train">{e(commute_text(f) or walk_text(f))}</p>{mates_line(f) if mates else ""}{fresh(f) if store.state(f) == store.UNCONFIRMED else ""}</div></a>{compare_button(f, compared)}</div>')


def homes(items):
    return f'<div class="homes">{"".join(items)}</div>'


def tray(side, href, most):
    """畫面最下面的比較列：選了哪幾間，隨時可以開始比。side：[(編號, 簡短名稱)]。"""
    if not side:
        return "<span hidden></span>"
    chosen = "".join(f'<span class="picked">{e(name)}<button type="button" data-act="compare:{n}" aria-label="把{e(name)}移出比較">×</button></span>' for n, name in side)
    go = f'<a class="start-compare" href="{e(href)}">開始比較</a>' if len(side) > 1 else '<span class="need">再加入一間即可比較</span>'
    return f'<div class="tray" role="region" aria-label="比較清單"><b>已選擇 {len(side)}／{most} 間</b><div>{chosen}</div>{go}</div>'


def rows(items):
    return f'<div class="rows">{"".join(items)}</div>'


def stale(updated, now=None):
    """太久沒更新時，在搜尋結果上面提醒。updated 是 TIME 的格式。"""
    if paths.FAKE:
        return ""
    hours = ((now or datetime.now(TAIPEI).replace(tzinfo=None)) - datetime.strptime(updated, TIME)).total_seconds() / 3600
    return f'<p class="old">房源資料已有 {int(hours // 24)} 天未更新，部分房源可能已出租。聯絡前請至 591 確認刊登狀態。</p>' if hours >= STALE_HOURS else ""


def count(total, near="", updated=""):
    """near：地圖頁用，例如「台大 20 分鐘內」。"""
    when = f"<small>{e(updated[5:])} 更新</small>" if updated and not paths.FAKE else ""
    return f'<h2 class="count">{f"{e(near)}，有 {number(total)} 間" if near else f"{number(total)} 間符合"}{when}</h2>{stale(updated) if updated else ""}'


def stay(params):
    """清除條件後，仍留在同一頁、同一種顯示方式。"""
    return {k: params[k] for k in ("page", "view") if params.get(k)}


def fold():
    """手機看地圖時，搜尋條件先收起來，按了才打開。寬畫面不顯示這顆按鈕。"""
    return '<button type="button" class="fold" data-fold aria-expanded="false">搜尋條件</button>'


def chips(params, chosen):
    """收在選單裡、從外面看不到的條件，列出來並可以逐一拿掉。chosen：(網址參數, 值, 顯示文字)；值是 None 就整項拿掉。"""
    off = lambda key, value: link(params, **{key: None}) if value is None else without(params, key, value)
    items = "".join(f'<a href="{e(off(key, value))}" aria-label="拿掉「{e(text)}」">{e(text)}<span>×</span></a>' for key, value, text in chosen)
    return f'<div class="chips">{items}<a class="clear" href="{e(link(stay(params)))}">清除全部條件</a><button type="button" class="copy" data-copy="">複製搜尋連結</button></div>'


def hero(total, low, href, trend="?page=market", spend="?sort=每月總支出由低到高", care="?page=check"):
    """首頁最上面：一句話、三個特色，和站在搜尋列上的貓頭鷹。low：比行情低的有幾間，href：只看那些的網址。"""
    more = f'<p class="talk">有 {number(low)} 間房源的開價低於預估行情，<a href="{e(href)}">查看房源</a></p>' if low else ""
    links = "".join(f'<a class="{css}" href="{e(where)}"><span>{text}</span></a>' for css, text, where in (("trend", "<i>租金</i>行情分析", trend), ("bill-of", "<i>每月</i>支出試算", spend), ("care", "<i>租屋</i>風險提醒", care)))
    return (f'<div class="hero"><div><h1>租屋前，掌握行情與實際支出</h1><p>整合雙北 {number(total)} 間房源，分析租金行情、每月支出與租屋風險。</p><nav class="gains" aria-label="網站特色">{links}</nav></div>'
            f'{more}<i class="owl"></i></div>')


def styles():
    """全站樣式。貓頭鷹做成背景圖，標籤和首頁共用一份。"""
    owl = b64encode(MARK_FILE.read_bytes()).decode()
    return f'<style>{CSS_FILE.read_text(encoding="utf-8")}:root{{--owl:url("data:image/svg+xml;base64,{owl}")}}</style>'


def tallies(groups):
    """在選項後面寫間數。groups：{元件的 key: [依選項順序的間數]}。寫在樣式裡，選項本身才不會每次都重建。"""
    lines = "".join(f'.st-key-{key} button:nth-of-type({i})::after{{content:"{number(n)}"}}' + (f'.st-key-{key} button:nth-of-type({i}):not([data-selected]){{color:#6b7885;border-style:dashed}}' if not n else "")
                    for key, totals in groups.items() for i, n in enumerate(totals, 1))
    return f"<style>{lines}</style>"


def picked_count(total):
    """篩選按鈕上的數字：選了幾個條件。"""
    return f'<style>.st-key-more_box button p::after{{content:"{total or ""}";margin-left:{6 if total else 0}px}}</style>'


def rent_bars(bars, beyond, chosen):
    """租金滑桿上面的分布，選到的範圍是藍色。"""
    top = max(bars) or 1
    inside = lambda i: i * store.RENT_BIN < chosen[1] and (i + 1) * store.RENT_BIN > chosen[0]
    body = "".join(f'<i{" class=on" if inside(i) else ""} style="height:{n / top * 100:.0f}%"></i>' for i, n in enumerate(bars))
    more = f"另外有 {number(beyond)} 間超過 {number(store.RENT_MAX)} 元。" if beyond else ""
    return f'<div class="bars" role="img" aria-label="每月租金分布">{body}</div><p class="meta">越高代表那個價位的房子越多。{more}</p>'


def nothing(params, hint="請調整租金範圍、增加行政區，或"):
    mark = b64encode(MARK_FILE.read_bytes()).decode()
    return (f'<div class="nothing"><img src="data:image/svg+xml;base64,{mark}" alt=""><div><h2>目前沒有符合條件的房源</h2>'
            f'<p>{e(hint)}<a href="{e(link(stay(params)))}">清除所有條件</a>。</p></div></div>')


def section(title, text, key):
    return f'<h2 class="part" id="at-{e(key)}">{e(title)}</h2>{note(text) if text else ""}'


def note(text):
    return f'<p class="note">{e(text)}</p>'


def gallery(listing):
    """寬畫面：一大四小的拼貼。手機：整排左右滑，後面的照片才會載入。"""
    urls = store.photos(listing)
    if not urls:
        return '<div class="photo empty wide">暫無照片</div>'
    shown = 5 if len(urls) >= 5 else 3 if len(urls) >= 3 else len(urls)
    images = "".join(f'<img src="{e(u)}" alt="房源照片 {i}"{"" if i <= shown else " class=extra"} loading="{"eager" if i <= shown else "lazy"}">' for i, u in enumerate(urls, 1))
    return f'<div class="gallery n{shown}" tabindex="0" aria-label="房源照片">{images}</div>'


def all_photos(listing):
    return '<div class="album">' + "".join(f'<img src="{e(u)}" alt="房源照片 {i}" loading="lazy">' for i, u in enumerate(store.photos(listing), 1)) + "</div>"


def summary(f):
    return f'<div class="summary"><h1>{e(title_of(f))}</h1><p>{e(f.get("address") or f["district"])}・{e(walk_text(f, exit_no=True))}</p>{commute_line(f)}{seen(f)}{badge(f)}</div>'


def seen(f):
    """什麼時候刊登、最近一次在 591 看到的時間。"""
    last = str(f.get("last_seen_at") or "")
    first, posted = day(f.get("found_at")), day(f.get("posted_at"))
    how = "詳細頁" if last[:16] and last[:16] <= str(f.get("crawled_at") or "")[:16] else "刊登清單"
    parts = [f"{posted}刊登" if posted else "", f"本站於 {first}首次收錄" if first and first != posted and not paths.FAKE else "", f"{day(last)}{last[11:16]} 已透過{how}確認房源仍在 591 刊登" if day(last) and not paths.FAKE else ""]
    wait = '<p class="fresh wait">最近一次核對時，591 清單未列出此房源。聯絡前請先確認刊登狀態。</p>' if store.state(f) == store.UNCONFIRMED else ""
    return (f'<p class="seen">{e("，".join(x for x in parts if x))}</p>' if any(parts) else "") + wait


def happened(x):
    """一筆異動寫成一句話。"""
    if x["event"] == "price" and x["rent"] and x["old_rent"]:
        return f'{"降" if x["rent"] < x["old_rent"] else "漲"}價 {number(abs(x["rent"] - x["old_rent"]))} 元'
    return {"new": "本站首次收錄", "gone": "下架", "back": "重新上架", "terms": f'出租條件異動：{x["note"]}'}.get(x["event"], "")


def history(events, rent):
    """租金和上下架紀錄。只有首次看到、之後沒變過的不列。"""
    told = [(x, happened(x)) for x in events if happened(x)]
    if not any(x["event"] != "new" for x, _ in told):
        return ""
    start = next((x["rent"] for x in events if x["rent"] and x["at"] >= str(datetime.now(TAIPEI).replace(tzinfo=None) - timedelta(days=30))), None)
    gap = rent - start if start else 0
    top = f'<p class="lead">近 30 天{"降" if gap < 0 else "漲"}了 {number(abs(gap))} 元，{"降" if gap < 0 else "漲"}幅 {abs(gap) / start * 100:.1f}%。</p>' if gap else ""
    rows = "".join(f'<li><time>{day(x["at"])}</time><b>{number(x["rent"]) + " 元" if x["rent"] and x["event"] != "gone" else "—"}</b><span>{e(words)}</span></li>' for x, words in told)
    return f'<div class="history"><h3>租金和上下架紀錄</h3>{top}<ol>{rows}</ol></div>'


def news(items):
    """收藏的變動。items：[(標題, 連結或空白, 發生什麼)]"""
    rows = "".join(f'<li>{f"""<a href="{e(href)}">{e(title)}</a>""" if href else f"<span>{e(title)}</span>"}<b>{e(what)}</b></li>' for title, href, what in items)
    return f'<div class="news"><h2>收藏房源有 {len(items)} 則異動</h2><ul>{rows}</ul></div>' if items else ""


def gone_note(near):
    more = '可參考下方的<a href="#at-near">鄰近相似房源</a>。' if near else ""
    return f'<p class="gone-note"><b>此房源已下架。</b>經查詢，591 已移除此筆刊登。{more}</p>'


def fit(x, names, weights, to, budget, change):
    """這間對你的適合度。平常只有一行，按了才看五項各幾分。x：advise.rank 的一筆；change：改預算和比重的連結。"""
    bars = "".join(f'<span>{e(name)}</span><em>{w}%</em><i style="--at:{x["scores"][k]}%"></i><b>{x["scores"][k]} 分</b>' for name, (k, w) in zip(names, weights.items()))
    basis = f"依預算 {number(budget)} 元{f'、到{to}' if to else ''}計算"
    return (f'<details class="fit"><summary><span>適合度 <b>{x["total"]}</b></span><u></u></summary><div class="fitbars">{bars}</div><p><a href="{e(change)}">調整預算與評分比重</a></p></details>'
            f'<p class="fitnote">{e(basis)}{f"<em>{e(x["over"])}</em>" if x["over"] else ""}</p>')


def must_pay(month, start, budget=None):
    """價格卡片裡的一張小帳單：租金加其他費用是每月總支出，勾選後再扣租補，最後是入住前要準備的。"""
    each = "每人" if month["people"] > 1 else ""
    more = lambda x: "起" if x["silent"] else ""
    total = round(month["average"], -1)
    rent = round(sum(x["normal"] * 8 + x["summer"] * 4 for x in month["lines"] if x["name"] == "租金") / 12, -1)
    line = lambda name, value, css="": f'<p class="{css}"><span>{name}</span><b>{value}</b></p>'
    out = line(f"{each}刊登租金", f"{number(rent)} 元") + line("水電、管理費等其他費用", f"＋{number(total - rent)} 元") + line(f"{each}預估每月總支出", f"{number(total)} 元{more(month)}", "sum")
    if budget is not None and total > budget:
        out += f'<p class="beyond">超出每月預算 {number(total - budget)} 元</p>'
    if month["grant"]:
        out += (f'<label class="with-aid"><input type="checkbox"><span>納入租金補貼（每月最高 {number(month["grant"])} 元）</span></label>'
                f'<div class="aided">{line("預估租金補貼", f"−{number(month["grant"])} 元")}{line("符合資格時，預估每月負擔", f"{number(total - month["grant"])} 元{more(month)}", "sum")}</div>')
    return f'<div class="paybox">{out}{line(f"{each}入住前需準備", f"{number(round(start["total"], -1))} 元{more(start)}", "first")}<a href="#at-cost">查看費用明細</a></div>'


def price_card(f, rating, aid, pay=""):
    changed = f'<p class="old">原本開價 {number(f["previous_rent"])} 元</p>' if f.get("previous_rent") and f["previous_rent"] != f["rent"] else ""
    return f'<div class="card"><p class="rent">{number(f["rent"])}<small>元／月</small></p>{changed}{verdict_line(f, rating)}{subsidy_brief(f, aid)}{pay}</div>'


def digest(f, rating, month, budget, warned, urgent=False):
    """詳細頁最上面的摘要：行情、支出、交通、注意事項各一句，先判斷值不值得往下看。warned：依嚴重程度排好的注意事項。"""
    tone, said = verdict(f, rating)
    if rating == predict.LABELS[0] and tone == "low":
        price = ("alert", f"開價明顯{said}，請先確認原因")
    else:
        price = ({"low": "good", "ok": "info", "over": "alert"}.get(tone, "none"), f"租金{said}" if tone in ("low", "over", "ok") else said)
    total, each = round(month["average"], -1), "每人" if month["people"] > 1 else ""
    known = f"{each}每月總支出約 {number(total)} 元"
    if budget is None:
        spent = ("info", f"{known}，含水電與網路")
    else:
        spent = ("alert", f"{known}，超出預算 {number(total - budget)} 元") if total > budget else ("good", f"{known}，未超過預算")
    way = commute_text(f) or walk_text(f)
    near = f.get("commute") <= 30 if f.get("commute") is not None else f.get("walk_m") is not None and f["walk_m"] / SPEED <= 10
    lost = f.get("walk_m") is None and f.get("commute") is None
    items = [price, spent, ("none" if lost else "good" if near else "info", way)]
    if warned:
        items.append(("danger" if urgent else "alert", f"{warned[0]}{f'，另有 {len(warned) - 1} 件事要注意' if len(warned) > 1 else ''}"))
    elif month["silent"]:
        items.append(("alert", f"刊登未列明{'、'.join(month['silent'])}，請先詢問金額"))
    else:
        items.append(("good", "刊登內容未見明顯風險"))
    names = {"good": "優點", "info": "參考", "alert": "留意", "danger": "重大風險", "none": "資料不足"}
    rows = "".join(f'<li class="{css}"><span>{names[css]}</span>{e(text)}</li>' for css, text in items)
    return f'<div class="digest"><h2>房源分析摘要</h2><ul>{rows}</ul></div>'


def points(f):
    items = [("房型", f["kind"]), ("坪數", ping_text(f.get("ping"))), ("樓層", floor_text(f))]
    return f'<dl class="points">{"".join(f"<div><dt>{k}</dt><dd>{e(v)}</dd></div>" for k, v in items)}</dl>'


def reasons(peers, items):
    if not items:
        return '<p class="quiet">各項條件對預估租金的個別影響均不明顯。</p>'
    body = "".join(f'<li><span>{e(explain.SHOWN.get(r["類別"], r["類別"]))}</span><span>{e(r["依據"])}</span><b>{"＋" if r["影響"] > 0 else "－"}{abs(r["影響"]) * 100:.0f}%</b></li>' for r in items)
    return f'<details class="reasons"><summary>行情區間估算方式</summary><p>以下列出各項條件對預估租金的影響，基準為{e(peers)}的平均租金：</p><ul>{body}</ul><p class="meta">依雙北房源的刊登價格推算，約涵蓋六成同房型房源的開價。實際成交價可能不同。</p></details>'


GROUPS = [("刊登已明確說明", (risk.SURE,)), ("尚待確認，建議看房時詢問", (risk.MAYBE,))]


URGENT = ("prepay",)                                # 看房前就要做決定的，放在分析結果最上面
POWER = ("electric", "ac_electric")                 # 講的都是電費怎麼算，合成一塊


def danger(f):
    """卡片上要用紅色先提醒的重大風險，沒有就空著。"""
    return next((x.title for x in risk.analyze(f.get("description"), f.get("title"), f).findings if x.key in URGENT), "")


def urgent(report):
    """最要緊的提醒，放在分析結果最上面。"""
    return "".join(f'<div class="urgent" role="alert"><h3>請暫緩付款：{e(x.title)}</h3>{said_by(x.quote, "房東寫")}<p>{e(x.note or "要求在看房前付款是常見的詐騙手法。")}{e(x.tip or "實地看房並核對出租人身分前，請勿付款。")}</p></div>'
                   for x in report.findings if x.key in URGENT)


def power(items):
    """電費：費率、冷氣怎麼算和要問的事集中在一起，同一條規定只寫一次。"""
    rows = "".join(f"<dt>{e(x.title)}</dt><dd>{said_by(x.quote, '刊登欄位' if x.source == '591 欄位' else '房東寫')}</dd>" for x in items)
    laws = "".join(f'<p class="law">{e(x)}</p>' for x in dict.fromkeys(x.law for x in items) if x)
    return (f'<li class="s{max(x.severity for x in items)}"><h4>電費計算方式</h4><dl class="power">{rows}</dl>{laws}'
            "<p>請向房東確認冷氣是否使用獨立電表、每度電費及能否查閱最近一期電費單。</p></li>")


def findings(report, skip=()):
    """注意事項，分成「有寫明」和「可能有」。skip：別的段落已經列過的，不再重複。"""
    shown = sorted((x for x in report.findings if x not in skip and x.key not in URGENT), key=lambda x: -x.severity)
    bills = [x for x in shown if x.key in POWER]
    if len(bills) < 2:
        bills = []
    if not shown and urgent(report):
        return ""
    if not shown:
        return '<p class="quiet">目前未從刊登內容中發現明顯風險，仍建議實地確認屋況。</p>'
    out = ""
    for name, levels in GROUPS:
        items = ""
        for x in (x for x in shown if x.level in levels):
            if x in bills:
                items += power(bills) if x is bills[0] else ""
                continue
            quote = said_by(x.quote, {"591 欄位": "刊登欄位", "系統比對": "刊登內容"}.get(x.source, "房東寫"))
            more = "".join(f'<p class="{css}">{e(text)}</p>' for css, text in (("", x.note), ("law", x.law)) if text)
            items += f'<li class="s{x.severity}"><h4>{e(x.title)}{"<small>AI 判讀</small>" if x.source == "AI" else ""}</h4>{quote}{more}</li>'
        out += f"<h3>{name}</h3><ul>{items}</ul>" if items else ""
    return f'<div class="findings">{out}</div>'


def positives(report):
    """房源優點，一行帶過。"""
    names = "、".join(title for title, _ in report.positives)
    return f'<p class="goods"><b>優點</b>{e(names)}</p>' if names else ""


def tips(report):
    items = "".join(f"<li>{e(x)}</li>" for x in report.tips)
    return f'<div class="grant"><h3>看房與簽約前的確認事項</h3><ul>{items}</ul></div>' if items else ""


def side_lists(report):
    good = "".join(f"<li>{e(title)}</li>" for title, _ in report.positives) or "<li>未特別說明</li>"
    missing = "".join(f"<li>{e(x.title)}</li>" for x in report.missing) or "<li>已列出主要資訊</li>"
    return f'<div class="sides"><div><h3>優點</h3><ul>{good}</ul></div><div><h3>尚待確認的資訊</h3><ul>{missing}</ul></div></div>'


FACTS = [("費用", [("押金", "deposit"), ("管理費", "management_fee"), ("電費", "electric_fee"), ("水費", "water_fee"), ("服務費", "service_fee"), ("租金已含", "rent_includes")]),
         ("租約和規定", [("最短租期", "min_lease"), ("可遷入", "move_in"), ("開伙", "cooking"), ("寵物", "pets"), ("性別", "only_for")]),
         ("房屋", [("格局", "layout"), ("建物", "building_type"), ("屋齡", "age"), ("電梯", "elevator"), ("已提供的設備", "equipment"), ("未提供的設備", "equipment_missing")])]
IN_FACTS = {"no_pet": "寵物", "no_cook": "開伙", "agent_fee": "服務費", "female_only": "性別"}      # 避雷分析的這幾項，費用和條件已經列出來


def fact_values(f):
    """每一列的內容。水電欄位空白時，改用房東在描述裡寫的。回傳 {名稱: (文字, 是不是房東寫的)}。"""
    quotes, out = costs.written(f), {}
    for _, lines in FACTS:
        for name, key in lines:
            text = f.get(key) or quotes.get(key)
            if text:
                out[name] = (text, key in quotes)
    if "水費" in (f.get("rent_includes") or ""):
        out.setdefault("水費", ("租金已含", False))
    if "電費" in (f.get("rent_includes") or ""):
        out.setdefault("電費", ("租金已含", False))
    if out.get("服務費") == ("收取服務費", False):
        out["服務費"] = ("另行收取，金額未列明", False)
    if "電費" in out and out["電費"] == out.get("水費"):
        out["水電費"] = out.pop("電費")
        del out["水費"]
    return out


def repeated(report, f):
    """避雷分析裡，和費用和條件講同一件事、又不嚴重的項目。"""
    values = fact_values(f)
    quoted = [re.sub(r"[\W_]+", "", text) for text, said in values.values() if said]
    same = lambda x: any(q and q in re.sub(r"[\W_]+", "", x.quote) for q in quoted) and x.category == "額外費用"
    return [x for x in report.findings if x.severity <= risk.LOW and (IN_FACTS.get(x.key) in values or same(x)) or (x.source == "AI" and x.severity <= risk.MID and same(x))]


def not_said(f, report=None):
    """刊登沒寫、看房時要問的項目。"""
    values, out = fact_values(f), []
    for group, lines in FACTS:
        names = [n for n, _ in lines]
        if group == "費用" and "水電費" in values:
            names[2:4] = ["水電費"]
        out += [n for n in names if n not in values and "設備" not in n and n not in ("租金已含", "性別")]
    return out + [x.title.removeprefix("是否有") for x in (report.missing if report else []) if x.key in ("window", "partition")]


ASK = {"押金": "押金是幾個月？退租時怎麼退？", "管理費": "是否另收管理費？每月金額為何？", "電費": "電費如何計算？每度收費多少元？", "水費": "水費如何計算？", "水電費": "水電費如何計算？", "服務費": "是否收取仲介服務費？如何計算？",
       "最短租期": "最短租期為多長？提前解約的違約金如何計算？", "可遷入": "最快什麼時候可以入住？", "開伙": "可以開伙嗎？", "寵物": "可以養寵物嗎？", "格局": "格局是幾房幾廳幾衛？", "建物": "是公寓、華廈還是電梯大樓？", "屋齡": "屋齡大概幾年？",
       "電梯": "大樓是否設有電梯？", "對外窗": "房間是否設有對外窗？", "隔間材質": "隔間是水泥、磚牆還是木板？"}


def questions(f, report=None):
    """可以直接貼給房東的問題。只問刊登沒寫清楚的，加上租補。"""
    asks = ["請問此房源目前仍可承租嗎？"] + [ASK.get(x, f"{x}是什麼情況？") for x in not_said(f, report)]
    if (f.get("subsidy") or subsidy.UNKNOWN) != subsidy.YES:
        asks.append("可以申請租金補貼嗎？")
    asks.append("是否可遷入戶籍及申報租金支出？")
    return f"您好，我想詢問「{title_of(f)}」（每月 {number(f['rent'])} 元）：\n" + "\n".join(f"{i}. {x}" for i, x in enumerate(asks, 1)) + "\n謝謝您！"


def ask_button(f, report=None):
    text = questions(f, report)
    return (f'<div class="asks"><details><summary>可以直接問房東的 {text.count(chr(10)) - 1} 個問題</summary><p>{"<br>".join(e(x) for x in text.splitlines())}</p></details>'
            f'<button type="button" class="add" data-copy="{e(text)}">複製看房問題</button></div>')


def facts(f, report=None):
    """有寫的才列出來；沒寫的收成一行，方便看房時問。"""
    values, out, silent = fact_values(f), "", not_said(f, report)
    for group, lines in FACTS:
        names = [n for n, _ in lines]
        if group == "費用" and "水電費" in values:
            names[2:4] = ["水電費"]
        rows = "".join(f'<div{" class=wide" if "設備" in n else ""}><dt>{n}</dt><dd>{e(values[n][0])}{"<small>房東在描述裡寫的</small>" if values[n][1] else ""}</dd></div>' for n in names if n in values)
        out += f'<h3>{group}</h3><dl class="facts">{rows}</dl>' if rows else ""
    ask = f'<p class="ask-list"><b>刊登未列明，請於看房時確認：</b>{e("、".join(silent))}</p>' if silent else ""
    return f'<div class="fact-groups">{out}</div>{ask}'


def similar_rows(others, differ, params):
    """others：房源 dict 清單；differ：每間和這間不同的地方。"""
    body = "".join(f'<a class="near" href="{e(link(params, id=o["id"]))}">{photo(o, "400x300")}<div><p class="rent">{number(o["rent"])}<small>元</small></p>'
                   f'<p>{e(o["district"])}・{ping_text(o.get("ping"))}・距離 {o["km"]:.1f} 公里</p><p>{e("、".join(d) or "條件幾乎相同")}</p></div></a>'
                   for o, d in zip(others, differ))
    return f'<div class="nears">{body}</div>'


def social(info):
    items = "".join(f"<li>{e(x)}</li>" for x in info["conditions"])
    return (f'<div class="social"><h3>{e(info["label"])}</h3><p>{e(info["text"])}</p><ul>{items}</ul>'
            f'<p class="meta">{e(info["note"])}　<a href="{e(info["source"])}">資料來源</a></p></div>')


def demo_note():
    return ('<p class="demo"><b>示範資料</b>這裡的房源、地址和租金都是虛構的，照片為示意圖，無法實際承租。</p>')


ISSUES = "https://github.com/yuhsin-kung/RentWise/issues/new"
MORE = '<p class="more-links"><a href="?page=about">關於租得懂</a><a href="?page=model">資料與模型</a><a href="?page=about#at-privacy">隱私權說明</a><a href="?page=about#at-report">回報問題</a></p>'


def about(updated, total, ai):
    """關於、資料、隱私和回報。寫的都要和程式實際做的一致；ai：這個網站有沒有開放 AI。"""
    real, mine = not paths.FAKE, "目前使用的瀏覽器" if paths.DEMO else "目前使用的電腦"
    parts = [
        ("project", "租得懂服務簡介", ["協助學生在看房前比較租金行情、估算每月總支出，並整理需向房東確認的事項。",
                                f"這是學生的期末專案，{'不是 591 官方網站，也' if real else ''}不是仲介，不收費，也不代為聯絡房東。"]),
        ("data", "資料來源", [f"房源來自 591 租屋網的公開刊登，經授權使用。目前共 {number(total)} 間，更新於 {updated}。部分房源可能已出租，聯絡前請至 591 確認刊登狀態。" if real else "這個示範版的房源、地址和租金都是虛構的。",
                             "公開房源前，系統會先移除電話、LINE、屋主姓氏及門牌號碼。" if real and paths.DEMO else "", "捷運站和步行路網來自 OpenStreetMap，地圖底圖來自內政部國土測繪中心，租金指數來自臺北市政府。"]),
        ("limit", "租金估算的限制", ["預估行情依雙北房源的刊登開價推算，與實際成交價可能不同。行情區間約涵蓋同房型六成房源，超出區間不一定代表開價異常。", "模型無法完整評估屋況、採光、噪音及裝潢新舊程度，建議實地看房確認。",
                               "通勤時間與水電費均為估算值。風險提醒僅依刊登文字分析，可能遺漏未揭露的資訊。"]),
        ("privacy", "隱私權說明", ["使用本站無須註冊，也無須提供姓名、電話或電子郵件。", f"收藏與比較清單儲存於{mine}，近期瀏覽紀錄儲存於目前使用的瀏覽器。" + ("本站伺服器不會保存這些紀錄。清除瀏覽資料時，相關紀錄也會一併刪除。" if paths.DEMO else ""),
                               "網址包含搜尋條件。分享連結時，對方可查看所選學校與預算。",
                               "僅在點選 AI 分析或 AI 推薦後，系統才會將房源描述或相關條件傳送至 Google Gemini。系統會先遮蔽貼上內容中的電話、LINE 與電子郵件地址。" if ai else "本站目前未開放 AI 功能。系統僅依內建規則分析貼上的描述，不會將內容傳送給第三方。",
                               ("照片由 591 提供，" if real else "照片由 Unsplash 提供，") + "本站使用 Google 字型及國土測繪中心的地圖服務。載入頁面時，這些服務提供者會收到您的 IP 位址。" + ("本站由 Streamlit 代管，伺服器可能保留一般連線紀錄。" if paths.DEMO else "")]),
        ("report", "回報問題", ["如發現行情資料有誤、房源已下架或網站功能異常，請提供房源編號或網址以利查詢。回報內容將公開顯示，請勿填寫電話、地址等個人資料。"])]
    more = {"data": '<p><a class="more" href="?page=model">查看模型準確度、資料處理與通勤估算方法</a></p>'}
    out = "".join(f'<section><h2 class="part" id="at-{key}">{title}</h2>{"".join(f"<p>{e(x)}</p>" for x in lines if x)}{more.get(key, "")}</section>' for key, title, lines in parts)
    return f'<h1 class="page">關於租得懂</h1>{jump([(key, title) for key, title, _ in parts])}<div class="about-page">{out}<p><a class="go" href="{ISSUES}" target="_blank" rel="noopener">到 GitHub 回報（需要帳號）</a></p></div>'


def footer(updated):
    if paths.DEMO and not paths.FAKE:
        return (f'<div class="footer"><p>租得懂並非 591 官方網站。房源經 591 租屋網授權使用，資料更新於 {e(updated)}，最新刊登狀態以 591 頁面為準。'
                f'預估行情與注意事項僅供參考，建議實地看房確認。收藏紀錄僅儲存於目前的瀏覽器。</p>{MORE}</div>')
    if paths.FAKE:
        return ('<div class="footer"><p>示範版房源皆為虛構，預估行情與注意事項僅供參考。收藏紀錄僅儲存於目前的瀏覽器。'
                '照片來自 <a href="https://unsplash.com">Unsplash</a>，<a href="https://github.com/yuhsin-kung/RentWise/blob/main/demo/photos.txt">查看程式碼與攝影師名單</a>。</p>' + MORE + '</div>')
    return (f'<div class="footer"><p>房源來自 591 租屋網，更新於 {e(updated)}。系統提供的預估行情與注意事項僅供參考，建議看房時逐項確認。</p>{MORE}</div>')


def brand():
    """左上角的 Logo，點了回首頁。"""
    data = b64encode(LOGO_FILE.read_bytes()).decode()
    return f'<a class="brand" href="?"><img src="data:image/svg+xml;base64,{data}" alt="租得懂 RentWise"></a>'
