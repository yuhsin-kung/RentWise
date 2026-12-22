"""畫面元件：把資料變成 HTML。房東寫的文字一律先跳脫，避免內容被當成網頁程式執行。"""

import math
import re
from base64 import b64encode
from html import escape
from urllib.parse import urlencode

from rentwise import costs, explain, paths, predict, risk, roommates, store, subsidy
from rentwise.paths import ROOT
from rentwise.social_housing import CONFIRMED, POSSIBLE
from rentwise.walk import SPEED

CSS_FILE = ROOT / "assets" / "style.css"
LOGO_FILE = ROOT / "assets" / "logo" / "logo-horizontal.svg"
ICON_FILE = ROOT / "assets" / "logo" / "favicon-64.png"
MARK_FILE = ROOT / "assets" / "logo" / "mark.svg"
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
        return "無法估算與捷運站的距離"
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
    return ("low", f"比行情低{amount}") if f["rent"] < low else ("over", f"比行情高{amount}")


def verdict_line(f, rating):
    tone, text = verdict(f, rating)
    return f'<p class="verdict {tone}">{e(text)}</p>'


def percent_text(gap):
    """和預估中間值差幾 %。"""
    return "和預估的中間值相同" if abs(gap) < .005 else f"比預估的中間值{'高' if gap > 0 else '低'} {abs(gap) * 100:.0f}%"


def ruler(f, rating):
    """行情尺：三段分別是低於、符合、高於預估行情，圓點是這間的開價。"""
    tone, _ = verdict(f, rating)
    low, high, predicted = f.get("rent_low"), f.get("rent_high"), f.get("predicted_rent")
    if tone == "none" or predicted is None:
        return f'<div class="ruler">{verdict_line(f, rating)}</div>'
    at = lambda rent: min(98.5, max(1.5, (rent / predicted - 1 + SPAN) / (2 * SPAN) * 100))
    here, a, b = at(f["rent"]), at(low), at(high)
    side = "start" if here < 12 else "end" if here > 88 else "mid"
    return (f'<div class="ruler {tone}">{verdict_line(f, rating)}<p>條件相近的房源，開價通常介於 {number(low)}～{number(high)} 元。這間的開價{percent_text(f["rent"] / predicted - 1)}。</p>'
            f'<div class="track"><b class="{side}" style="left:{here:.1f}%">{number(f["rent"])} 元</b><i class="low" style="left:0;width:{a:.1f}%"></i>'
            f'<i class="mid" style="left:{a:.1f}%;width:{b - a:.1f}%"></i><i class="high" style="left:{b:.1f}%;width:{100 - b:.1f}%"></i>'
            f'<u style="left:{here:.1f}%"></u><span style="left:{a:.1f}%">{number(low)}</span><span style="left:{b:.1f}%">{number(high)}</span></div>'
            '<p class="ends"><span>低於行情</span><span>高於行情</span></p></div>')


def subsidy_mark(f):
    """卡片上固定同一個位置，一眼看得出能不能租補。"""
    text = f.get("subsidy") or subsidy.UNKNOWN
    tone = "yes" if text == subsidy.YES else "none" if text == subsidy.UNKNOWN else "no"
    return f'<span class="subsidy {tone}">{e(text)}</span>'


SUBSIDY_TITLE = {subsidy.YES: "可以申請", subsidy.NO: "不能申請", subsidy.UNKNOWN: "刊登內容未提及", subsidy.ROOFTOP: "頂樓加蓋，多半申請不到",
                 subsidy.MIXED: "刊登資訊前後不一致", subsidy.ASK: "需另行洽談"}


def subsidy_brief(f, info):
    """價格卡片裡的租補：緊接在租金下面，先說能不能申請，再說差多少錢。"""
    status, most = info["status"], number(info["most"])
    tone = "yes" if status == subsidy.YES else "none" if status == subsidy.UNKNOWN else "no"
    if f.get("after_subsidy"):
        text = "開價已扣除補助，若未取得補助，實際支出會更高"
    elif f.get("social_housing") == CONFIRMED:
        text = "社會住宅的補助不能和租補同時領"
    elif info["after"]:
        text = f"學生每月最多領 {most} 元，<span class='whole'>等於付 <b>{number(info['after'])} 元</b></span>"
    elif status == subsidy.YES:
        text = f"學生每月最多領 {most} 元"
    elif status in (subsidy.UNKNOWN, subsidy.ASK, subsidy.MIXED):
        text = f"若符合資格，每月最高可領 {most} 元"
    else:
        text = "看原因和規定"
    return f'<a class="aid {tone}" href="#at-subsidy"><strong>租補：{SUBSIDY_TITLE[status]}</strong><span>{text}</span></a>'


def jump(parts):
    """詳細頁很長，先列出有哪些段落，按了直接跳過去。"""
    return '<nav class="jump" aria-label="這一頁的內容">' + "".join(f'<a href="#at-{key}">{e(name)}</a>' for key, name in parts) + "</nav>"


def subsidy_box(info):
    quote = f"<blockquote>{e(info['quote'])}</blockquote>" if info["quote"] else ""
    after = f"，若領取全額補貼，每月負擔約為 {number(info['after'])} 元" if info["after"] else ""
    items = "".join(f"<li>{e(x)}</li>" for x in info["conditions"])
    tone = "" if info["status"] in (subsidy.YES, subsidy.UNKNOWN) else " over"
    title = SUBSIDY_TITLE[info["status"]]
    return (f'<div class="grant"><p class="verdict{tone}">{title}</p>{quote}<p>{e(info["text"])}</p>'
            f'<h3>學生每月能領多少補貼？</h3><p>若為單身且未滿 40 歲，在此區每月最高可領 <b>{number(info["most"])} 元</b>{after}。</p>'
            f'<details><summary>申請條件（{len(info["conditions"])} 項）</summary><ul>{items}</ul></details><p class="meta">{e(info["note"])}　<a href="{e(info["source"])}">115 年度申請書</a></p></div>')


def mates_line(f):
    """有寫室友才多這一行。"""
    known = (f.get("roommates") or roommates.UNKNOWN) != roommates.UNKNOWN
    return f'<p>室友：{e(f["roommates_text"])}</p>' if known else ""


def mates_box(info):
    known = info["group"] != roommates.UNKNOWN
    text = roommates.short(info)
    title = "刊登內容未提供目前的室友資訊" if not known else f"目前室友 {text}" if info["women"] or info["men"] else text
    quotes = "".join(f"<li>{e(x if len(x) <= 80 else x[:80] + '…')}</li>" for x in info["quotes"])
    people = f"<h3>房東的介紹</h3><ul>{quotes}</ul>" if quotes else ""
    bills = f'<h3>水電費分攤方式</h3><blockquote>{e(info["bills"])}</blockquote>' if info["bills"] else ""
    return (f'<div class="grant"><p class="verdict">{e(title)}</p>{people}{bills}'
            '<h3>注意事項</h3><ul><li>室友可能更換，建議簽約前再次確認合住人數。</li>'
            '<li>若水電費按人數分攤，建議先確認如何查看帳單，以及有人搬離時怎麼計費。</li>'
            '<li>建議以文字記錄打掃分工、訪客留宿及安靜時段等約定。</li></ul></div>')


def amount(value):
    """試算的金額取到十元，免得看起來像精準的帳單。"""
    return number(round(value, -1))


def cost_lines(lines):
    out = ""
    for name, value, basis, kind, hot in lines:
        tag = '<b class="guess">估</b>' if kind == costs.GUESS else ""
        more = f"<small>夏天 {amount(hot)}</small>" if hot is not None and round(hot, -1) != round(value, -1) else ""
        out += f'<li><span>{e(name)}</span><span>{tag}{e(basis)}</span><strong>{amount(value)} 元{more}</strong></li>'
    return f'<ul class="bill">{out}</ul>'


def cost_box(f, month, start):
    each = "每人" if month["people"] > 1 else ""
    after = f'<p class="after">若領取全額租補，每月可少付 {number(month["grant"])} 元，預估支出約為 <b>{amount(month["average"] - month["grant"])} 元</b>。</p>' if month["grant"] else ""
    if month["people"] > 1 and f.get("subsidy") == subsidy.YES:
        after = '<p class="after">這間房源標示可申請租補。合租時須個別計算補貼金額，因此試算結果尚未扣除租補。</p>'
    cut = '<p class="warn">開價已扣除補助。若未取得補助，實際租金會更高。</p>' if f.get("after_subsidy") else ""
    unknown = lambda names: f'<p class="meta">刊登內容未列出{e("、".join(names))}，本次試算尚未計入。建議簽約前確認金額。</p>' if names else ""
    lines = cost_lines([(x["name"], x["normal"], x["basis"], x["kind"], x["summer"]) for x in month["lines"]])
    return (f'<div class="cost"><p class="total">{each}每月約 {amount(month["average"])} 元</p>'
            f'<p class="meta">平時每月約 {amount(month["normal"])} 元，夏季（6～9 月）每月約 {amount(month["summer"])} 元，全年約 {amount(month["year"])} 元。</p>{share_bar(month["lines"])}{share_key([month])}{after}{cut}{lines}{unknown(month["silent"])}'
            f'<h3>入住首月，{each}需準備約 {amount(start["total"])} 元</h3>{cost_lines([(*x, None) for x in start["lines"]])}{unknown(start["silent"])}'
            f'<p class="meta">標示「估」的金額依一般用量推算，實際費用以帳單為準。電費依台電 114 年 10 月起的<a href="{costs.SOURCE}">住宅電價</a>試算。</p></div>')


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


PARTS = [("租金", ("租金",)), ("管理費", ("管理費",)), ("水電、瓦斯、網路", ("電費", "水費", "瓦斯", "網路")), ("交通及其他費用", ("交通及其他費用",))]


PAGES = [("", "找房"), ("match", "幫你選"), ("check", "AI 避雷"), ("market", "行情"), ("saved", "收藏")]


def nav(total, here, links):
    """右上角的入口。here 是目前在哪一頁，詳細頁是 None。links：{頁面: 網址}，已經帶著搜尋條件。"""
    current = ' aria-current="page"'
    items = "".join(f'<a href="{e(links[key])}"{current if here == key else ""}>{name}{f"<b>{total}</b>" if key == "saved" and total else ""}</a>' for key, name in PAGES)
    return f'<nav class="nav" aria-label="主要功能">{items}</nav>'


def comparison(homes, groups, silent, saved, params):
    """並排表格。最上面是照片和名稱，左右滑動時項目名稱固定不動。"""
    heads = "".join(f'<th scope="col"><a href="{e(link(params, id=f["id"]))}">{photo(f, "400x300")}<span>{e(title_of(f))}</span></a>{changed(f, saved.get(f["id"]))}'
                    f'<button type="button" class="out" data-act="compare:{f["id"]}">移出比較</button></th>' for f in homes)
    body = ""
    for name, lines in groups:
        body += f'<tr class="group"><th scope="rowgroup" colspan="{len(homes) + 1}"><span>{e(name)}</span></th></tr>'
        for label, cells in lines:
            body += f'<tr><th scope="row">{e(label)}</th>' + "".join(
                f'<td class="{e(c["tone"])}{" best" if c["best"] else ""}{"" if c["text"] else " unknown"}">{e(c["text"] or "未提供")}{f"<em>{e(c['best'])}</em>" if c["best"] else ""}</td>' for c in cells) + "</tr>"
    missing = f'<p class="meta">所有房源皆未提供{e("、".join(silent))}</p>' if silent else ""
    return f'<div class="compare n{len(homes)}" tabindex="0" role="region" aria-label="房源比較表"><table><thead><tr><td></td>{heads}</tr></thead><tbody>{body}</tbody></table></div>{missing}'


def cost_brief(month):
    """貼上描述時的簡短試算。"""
    lines = cost_lines([(x["name"], x["normal"], x["basis"], x["kind"], x["summer"]) for x in month["lines"]])
    silent = f'<p class="meta">描述未提及{e("、".join(month["silent"]))}，尚未計入。</p>' if month["silent"] else ""
    return (f'<div class="cost"><p class="total">每月約 {amount(month["average"])} 元</p><p class="meta">夏季（6～9 月）每月約 {amount(month["summer"])} 元，全年約 {amount(month["year"])} 元。</p>'
            f'{lines}{silent}</div>')


def against_market(rent, place, s):
    if not s:
        return note(f"{place}的房源較少，暫時無法比較行情。")
    side = "低於多數房源，付款前請先實地看房並核對出租人身分" if rent < s["low"] else "高於多數房源，建議多比較幾間" if rent > s["high"] else "落在常見範圍內"
    return lead(f"{place}的開價多半在 {number(s['low'])}～{number(s['high'])} 元，中位數為 {number(s['middle'])} 元。這間的租金{side}。")


def share_bar(lines, top=None):
    """每月支出由哪些錢組成。top 是比較時最貴的那間，讓長度可以互相比。"""
    parts = [(name, sum(x["normal"] * 8 + x["summer"] * 4 for x in lines if x["name"] in members) / 12) for name, members in PARTS]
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


def cost_compare(homes, months):
    """幾間房源每月支出的長條，長度可以直接比。"""
    top = max(m["average"] for m in months)
    rows = "".join(f'<li><span>{e(title_of(f))}</span><div>{share_bar(m["lines"], top)}</div><strong>{"每人 " if m["people"] > 1 else ""}{amount(m["average"])} 元</strong></li>' for f, m in zip(homes, months))
    return f'<div class="spend"><h3>每月預估總支出</h3>{share_key(months)}<ul>{rows}</ul></div>'


def kinds(rows, chosen):
    """四種房型的比較表。"""
    percent = lambda v: f"{v * 100:.0f}%"
    body = "".join(f'<tr{" class=on" if r["kind"] == chosen else ""}><th scope="row">{e(r["kind"])}</th><td>{r["total"]:,}</td><td><b>{number(r["middle"])}</b></td><td>{number(r["low"])}～{number(r["high"])}</td><td>{r["ping"]:g} 坪</td>'
                   f'<td>{percent(r["subsidy"])}</td><td>{percent(r["cook"])}</td><td>{percent(r["pet"])}</td><td>{percent(r["lift"])}</td></tr>' for r in rows)
    heads = "".join(f'<th scope="col">{x}</th>' for x in ("房型", "房源數", "中位數", "中間 50% 的範圍", "常見坪數", "註明可申請租補", "可開伙", "可養寵物", "有電梯"))
    return f'<div class="scores"><table class="kinds"><thead><tr>{heads}</tr></thead><tbody>{body}</tbody></table></div>'


def market_top(place, kind, s, href):
    """行情頁最上面的一句話和數字。"""
    return (f'<div class="top"><p>{e(place)}的{e(kind)}，每月開價多半在</p><p class="big">{number(s["low"])}～{number(s["high"])} 元</p>'
            f'<p>租金中位數為 {number(s["middle"])} 元，共 {s["total"]:,} 間。<a href="{e(href)}">查看這些房源</a></p></div>')


def plain_table(heads, rows):
    head = "".join(f'<th scope="col">{e(x)}</th>' for x in heads)
    body = "".join(f'<tr><th scope="row">{e(r[0])}</th>{"".join(f"<td>{e(x)}</td>" for x in r[1:])}</tr>' for r in rows)
    return f'<div class="scores"><table><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table></div>'


def lead(text, after=""):
    return f'<p class="lead">{e(text)}{after}</p>'


def advice(ranked, said, params, reasons, swaps=(), kept=None):
    """kept：全站推薦時傳入已收藏的編號，每間多一顆收藏鈕。
    幫你選的排名。reasons 是每一間程式寫的 (適合, 要注意)，一定會顯示；AI 寫的只是補充。"""
    fill = lambda text: re.sub(r"(?:房源)?\s*(?<![A-Za-z])([A-D])(?![A-Za-z])\s*(房源)?", lambda m: f"第 {'ABCD'.index(m[1]) + 1} 名{'的房源' if m[2] else ''}", e(text))
    top = f"<p>{fill(said['opening'])}</p>" if said and said["opening"] else ""
    if said and (said["need"] or said["unknown"]):
        rows = "".join(f'<tr><th scope="row">{e(k)}</th>{"".join(f"<td>{e(v)}</td>" for v in values)}</tr>' for k, values in said["need"])
        heads = "".join(f'<th scope="col">第 {i} 名</th>' for i in range(1, min(4, len(ranked)) + 1))
        table = f'<div class="scores"><table><thead><tr><th scope="col"></th>{heads}</tr></thead><tbody>{rows}</tbody></table></div>' if rows else ""
        unknown = f'<p>{"其他細節" if rows else "你提到的需求"}尚無相關資訊，建議看房時再確認。</p>' if said["unknown"] else ""
        top += f"<h3>其他租屋需求</h3>{table}{unknown}"
    if top:
        top = f'<div class="said">{top}<p class="meta">推薦理由由 AI 撰寫，數字、開伙規定、寵物限制與設備均已核對。表格直接引用房源資料。</p></div>'
    if swaps:
        place = {x["home"]["id"]: i for i, x in enumerate(ranked, 1)}
        groups = {}
        for mode, n in swaps:
            groups.setdefault(place[n], []).append(mode)
        over = lambda n: f"（{ranked[n - 1]['over']}）" if ranked[n - 1].get("over") else ""
        top += '<p class="swaps">' + "；".join(f"若你最重視{'或'.join(m.removesuffix('優先') for m in modes)}，也可以考慮第 {n} 名{over(n)}" for n, modes in sorted(groups.items())) + "。</p>"
    items = ""
    for i, (x, (good, watch)) in enumerate(zip(ranked, reasons)):
        f, own = x["home"], said and said["homes"].get("ABCD"[i:i + 1])
        note = f'<p class="watch"><b>建議先確認</b>{e(watch)}</p>' if watch else ""
        items += (f'<li><span class="rank">{i + 1}</span><a href="{e(link(params, id=f["id"]))}">{photo(f, "400x300")}</a><div><h3><a href="{e(link(params, id=f["id"]))}">{e(title_of(f))}</a></h3>'
                  f'<p class="meta">{number(f["rent"])} 元・{e(f["kind"])}・{e(f["district"])} {subsidy_mark(f)}</p>{level_mark(x)}<p>{e(good)}</p>'
                  f'{f"<p>{fill(own)}</p>" if own else ""}{note}{save_button(f, f["id"] in kept) if kept is not None else ""}</div><p class="score"><b>{x["total"]}</b> 分</p></li>')
    return f'{top}<ol class="advice">{items}</ol>'


def level_mark(x):
    """超出預算多少；三成以上另外說明為什麼排在後面。"""
    if not x.get("over"):
        return ""
    return f'<p class="level{" far" if x["far"] else ""}">{e(x["over"])}{"，不列為優先推薦" if x["far"] else ""}</p>'


def over_budget(place, gap, href, whose="目前收藏的房源"):
    """每一間都超出預算時，先說清楚，再給下一步。"""
    return (f'<div class="tight"><h3>{e(whose)}皆超出你的每月預算</h3><p>其中第 {place} 名的預估支出最低，但每月仍超出 {number(gap)} 元。建議調整搜尋條件，查看更多符合預算的房源。</p>'
            f'<a class="go" href="{e(href)}">尋找預算內房源</a></div>')


def radars(ranked, names, labels=None):
    """每間一張雷達圖，越往外分數越高。疊在一起會互相遮住，所以分開畫。

    Streamlit 會濾掉網頁裡的 SVG，所以線條做成圖片，文字另外疊上去。
    """
    wide, tall, size = 300, 200, 66
    spin = [math.tau * i / len(names) - math.pi / 2 for i in range(len(names))]
    at = lambda angle, r: (wide / 2 + r * math.cos(angle), tall / 2 + 6 + r * math.sin(angle))
    ring = lambda values: " ".join("{:.1f},{:.1f}".format(*at(a, size * v / 100)) for a, v in zip(spin, values))
    grid = "".join(f'<polygon points="{ring([v] * len(names))}" fill="none" stroke="#cbd5df"/>' for v in (50, 100))
    out = ""
    for i, x in enumerate(ranked, 1):
        scores = [x["scores"][k] for k in names]
        lines = (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {wide} {tall}">{grid}'
                 f'<polygon points="{ring(scores)}" fill="#2a5b93" fill-opacity=".2" stroke="#2a5b93" stroke-width="2" stroke-linejoin="round"/></svg>')
        words = ""
        for angle, name, score in zip(spin, labels or names, scores):
            left, top = at(angle, size + 14)
            side = "mid" if abs(math.cos(angle)) < .2 else "right" if math.cos(angle) > 0 else "left"
            words += f'<span class="{side}" style="left:{left / wide * 100:.1f}%;top:{top / tall * 100:.1f}%">{e(name)} {score}</span>'
        said = "、".join(f"{k} {v} 分" for k, v in zip(labels or names, scores))
        out += (f'<figure><div><img alt="{e(said)}" src="data:image/svg+xml;base64,{b64encode(lines.encode()).decode()}">{words}</div>'
                f'<figcaption>{i}. {e(title_of(x["home"]))}</figcaption></figure>')
    return f'<div class="radars">{out}</div>'


def score_table(ranked, weights, labels=None):
    heads = "".join(f'<th scope="col">{e(k)}<small>{w:.0f}%</small></th>' for k, w in zip(labels or weights, weights.values()))
    body = "".join(f'<tr><th scope="row">{i}. {e(title_of(x["home"]))}</th>{"".join(f"<td>{x['scores'][k]}</td>" for k in weights)}<td><b>{x["total"]}</b></td></tr>' for i, x in enumerate(ranked, 1))
    return f'<div class="scores"><table><thead><tr><th scope="col">房源</th>{heads}<th scope="col">總分</th></tr></thead><tbody>{body}</tbody></table></div>'


def changed(f, kept):
    """收藏之後改過價。"""
    gap = f["rent"] - kept["rent"] if kept and kept["rent"] else 0
    return f'<p class="verdict {"over" if gap > 0 else "low"}">收藏後{"漲" if gap > 0 else "降"}了 {number(abs(gap))} 元</p>' if gap else ""


def compare_button(f, on):
    return f'<button type="button" class="add" data-act="compare:{f["id"]}" aria-pressed="{"true" if on else "false"}">{"已在比較中" if on else "加入比較"}</button>'


def save_button(f, on):
    return f'<button type="button" class="add" data-act="save:{f["id"]}" aria-pressed="{"true" if on else "false"}">{"已收藏" if on else "收藏這間"}</button>'


def gone(items):
    """已經下架的收藏。items：[(編號, 收藏時的資料)]"""
    body = "".join(f'<li><span>{e(" ".join(SYMBOLS.sub(" ", risk.mask(x["title"] or "")).split()) or n)}</span>{f"<span>{number(x['rent'])} 元</span>" if x["rent"] else ""}'
                   f'<button type="button" class="out" data-act="save:{n}">取消收藏</button></li>' for n, x in items)
    return f'<div class="gone"><ul>{body}</ul></div>'


def monthly_line(f):
    """卡片上的每月總支出，和詳細頁的試算相同。"""
    if f.get("monthly") is None:
        return '<p class="monthly"><span>每月</span>總支出需另行確認</p>'
    silent = f'<small>未含{e(f["monthly_silent"])}</small>' if f.get("monthly_silent") else ""
    return f'<p class="monthly"><span>每月</span>總支出約 <b>{number(f["monthly"])}</b> 元{"起" if silent else ""}{silent}</p>'


def commute_line(f):
    return f'<p class="commute">{e(commute_text(f))}</p>' if f.get("commute") is not None else '<p class="commute">缺少位置資訊，無法估算通勤</p>' if f.get("commute_to") else ""


def row(f, rating, warnings, href, saved=False, extra=""):
    """搜尋結果的一間。每張卡片同一種資訊都在同一行，方便橫著比。"""
    facts = "・".join(f'<span class="part-of">{e(x)}</span>' for x in (f["kind"], ping_text(f.get("ping")), floor_text(f)))
    more = f"（共 {len(warnings)} 項）" if len(warnings) > 1 else ""
    notes = f'<p class="warn">請留意{e(warnings[0])}{more}</p>' if warnings else ""
    return (f'<div class="cell">{heart(f, saved)}<a class="row" href="{e(href)}">{photo(f, "1000x")}{badge(f)}<p class="rent">{number(f["rent"])}<small>元／月</small>{subsidy_mark(f)}</p>'
            f'{monthly_line(f)}{verdict_line(f, rating)}<p class="facts-line">{facts}</p><p>{e(f["district"])}・{e(walk_text(f))}</p>{commute_line(f)}{mates_line(f)}<h3>{e(title_of(f))}</h3>{notes}</a>{extra}</div>')


def ranking(stats, kind, params):
    """各區行情，便宜到貴。點區名就只看那一區。"""
    top = stats["median"].max()
    body = "".join(f'<li><a href="{e(link(params, district=x.district))}"><span>{e(x.district)}</span><i><b style="width:{x.median / top * 100:.0f}%"></b></i>'
                   f'<em>{number(x.median)}</em></a></li>' for x in stats.itertuples())
    return f'<div class="ranking"><h3>各區{e(kind)}行情，由低到高</h3><p class="meta">月租金中位數（元）</p><ol>{body}</ol></div>'


def picks(items, total):
    """地圖上點到的房源。"""
    return f'<div class="picks"><h3>此區共有 {total} 間房源</h3>{"".join(items)}</div>'


def pick(f, rating, href, saved=False):
    facts = "・".join([ping_text(f.get("ping")), floor_text(f)])
    return (f'<div class="cell">{heart(f, saved)}<a class="pick" href="{e(href)}">{photo(f, "400x300")}<div><p class="rent">{number(f["rent"])}<small>元</small>{subsidy_mark(f)}</p>'
            f'{monthly_line(f)}{verdict_line(f, rating)}<p>{e(facts)}</p><p>{e(commute_text(f) or walk_text(f))}</p>{mates_line(f)}</div></a></div>')


def map_legend(levels):
    """levels：[(第幾級, 最低, 最高)]"""
    far = "".join(f'<span><i class="step{step}"></i>{number(low)}{f"～{number(high)}" if high > low else ""}</span>' for step, low, high in levels)
    near = '<span><i class="low"></i>低於行情</span><span><i class="ok"></i>接近行情或資料不足</span><span><i class="over"></i>高於行情</span>'
    return f'<div class="legend"><p><b>各區</b>{far}</p><p><b>放大後</b>{near}</p></div>'


def rows(items):
    return f'<div class="rows">{"".join(items)}</div>'


def count(total, kind=""):
    return f'<h2 class="count">{number(total)} 間{e(kind)}符合</h2>'


def stay(params):
    """清除條件後，仍留在同一頁、同一種顯示方式。"""
    return {k: params[k] for k in ("page", "view") if params.get(k)}


def chips(params, chosen):
    """收在選單裡、從外面看不到的條件，列出來並可以逐一拿掉。chosen：(網址參數, 值, 顯示文字)；值是 None 就整項拿掉。"""
    off = lambda key, value: link(params, **{key: None}) if value is None else without(params, key, value)
    items = "".join(f'<a href="{e(off(key, value))}" aria-label="拿掉「{e(text)}」">{e(text)}<span>×</span></a>' for key, value, text in chosen)
    return f'<div class="chips">{items}<a class="clear" href="{e(link(stay(params)))}">清除全部條件</a></div>'


FEATURES = [("market", "租金行情", "看懂開價是否合理"), ("check", "AI 避雷", "找出容易忽略的細節"), ("cost", "成本試算", "掌握每月居住成本"), ("match", "智慧推薦", "找到適合自己的房源")]


def hero(total, links):
    """首頁最上面：一句話說明能做什麼，接著是四個主要功能的入口。"""
    items = "".join(f'<a href="{e(links[key])}"><b>{name}</b><span>{text}</span></a>' for key, name, text in FEATURES)
    return (f'<div class="hero"><h1>先看懂開價，再去看房。</h1><p>整合雙北 {number(total)} 間房源，用 AI 分析租屋細節、比較市場行情，幫你算清楚每個月的實際支出。</p></div>'
            f'<nav class="features" aria-label="功能介紹">{items}</nav>')


def tallies(groups):
    """在選項後面寫間數。groups：{元件的 key: [依選項順序的間數]}。寫在樣式裡，選項本身才不會每次都重建。"""
    lines = "".join(f'.st-key-{key} button:nth-of-type({i})::after{{content:"{number(n)}"}}' + (f'.st-key-{key} button:nth-of-type({i}):not([data-selected]){{color:#6b7885;border-style:dashed}}' if not n else "")
                    for key, totals in groups.items() for i, n in enumerate(totals, 1))
    return f"<style>{lines}</style>"


def rent_bars(bars, beyond, chosen):
    """租金滑桿上面的分布，選到的範圍是藍色。"""
    top = max(bars) or 1
    inside = lambda i: i * store.RENT_BIN < chosen[1] and (i + 1) * store.RENT_BIN > chosen[0]
    body = "".join(f'<i{" class=on" if inside(i) else ""} style="height:{n / top * 100:.0f}%"></i>' for i, n in enumerate(bars))
    more = f"另外有 {number(beyond)} 間超過 {number(store.RENT_MAX)} 元。" if beyond else ""
    return f'<div class="bars" role="img" aria-label="每月租金分布">{body}</div><p class="meta">越高代表那個價位的房子越多。{more}</p>'


def nothing(params):
    mark = b64encode(MARK_FILE.read_bytes()).decode()
    return (f'<div class="nothing"><img src="data:image/svg+xml;base64,{mark}" alt=""><div><h2>目前沒有符合條件的房源</h2>'
            f'<p>試試調整租金範圍、增加行政區，或<a href="{e(link(stay(params)))}">清除所有條件</a>。</p></div></div>')


def no_match(budget, lowest, params):
    """推薦頁沒有符合預算的房源時，告訴使用者差多少。"""
    text = f"符合其他條件的房源中，每月總支出最低約 {number(lowest)} 元。試試提高預算，或放寬其他條件。" if lowest is not None and lowest == lowest else "試試減少條件，或多選幾個行政區。"
    return f'<div class="nothing"><div><h2>目前沒有每月 {number(budget)} 元以內的合適房源</h2><p>{text}也可以<a href="{e(link(stay(params)))}">清除所有條件</a>。</p></div></div>'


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
    return f'<div class="summary"><h1>{e(title_of(f))}</h1><p>{e(f.get("address") or f["district"])}・{e(walk_text(f, exit_no=True))}</p>{commute_line(f)}{badge(f)}</div>'


def price_card(f, rating, aid):
    changed = f'<p class="old">原本開價 {number(f["previous_rent"])} 元</p>' if f.get("previous_rent") and f["previous_rent"] != f["rent"] else ""
    return f'<div class="card"><p class="rent">{number(f["rent"])}<small>元／月</small></p>{changed}{verdict_line(f, rating)}{subsidy_brief(f, aid)}{points(f)}</div>'


def points(f):
    items = [("房型", f["kind"]), ("坪數", ping_text(f.get("ping"))), ("樓層", floor_text(f)), ("押金", f.get("deposit") or "未提供")]
    return f'<dl class="points">{"".join(f"<div><dt>{k}</dt><dd>{e(v)}</dd></div>" for k, v in items)}</dl>'


def reasons(peers, items):
    if not items:
        return '<p class="quiet">模型未找出對預估租金影響特別明顯的條件。</p>'
    body = "".join(f'<li><span>{e(explain.SHOWN.get(r["類別"], r["類別"]))}</span><span>{e(r["依據"])}</span><b>{"＋" if r["影響"] > 0 else "－"}{abs(r["影響"]) * 100:.0f}%</b></li>' for r in items)
    return f'<div class="reasons"><p>與{e(peers)}的平均租金相比，以下條件會使預估租金上升或下降。</p><ul>{body}</ul></div>'


def findings(report):
    if not report.findings:
        return '<p class="quiet">目前未從刊登內容中發現明顯風險，仍建議實地確認屋況。</p>'
    out = []
    for x in sorted(report.findings, key=lambda x: -x.severity):
        quote = f"<blockquote>{e(x.quote)}</blockquote>" if x.quote else ""
        note = f"<p>{e(x.note)}</p>" if x.note else ""
        law = f'<p class="law">{e(x.law)}</p>' if x.law else ""
        origin = "AI 判讀" if x.source == "AI" else x.source
        out.append(f'<li class="s{x.severity}"><h3>{e(x.title)}</h3><p class="meta">{e(x.level)}・{e(origin)}</p>{quote}{note}{law}</li>')
    return f'<ul class="findings">{"".join(out)}</ul>'


def tips(report):
    items = "".join(f"<li>{e(x)}</li>" for x in report.tips)
    return f'<div class="grant"><h3>看房和簽約前可以做的事</h3><ul>{items}</ul></div>' if items else ""


def side_lists(report):
    good = "".join(f"<li>{e(title)}</li>" for title, _ in report.positives) or "<li>未特別說明</li>"
    missing = "".join(f"<li>{e(x.title)}</li>" for x in report.missing) or "<li>已列出主要資訊</li>"
    return f'<div class="sides"><div><h3>優點</h3><ul>{good}</ul></div><div><h3>尚待確認的資訊</h3><ul>{missing}</ul></div></div>'


FACTS = [("押金", "deposit"), ("管理費", "management_fee"), ("水費", "water_fee"), ("電費", "electric_fee"), ("服務費", "service_fee"),
         ("租金已含", "rent_includes"), ("最短租期", "min_lease"), ("可遷入", "move_in"), ("格局", "layout"), ("建物", "building_type"), ("屋齡", "age"),
         ("電梯", "elevator"), ("開伙", "cooking"), ("寵物", "pets"), ("已提供的設備", "equipment"), ("未提供的設備", "equipment_missing")]


def facts(f):
    body = "".join(f'<div><dt>{name}</dt><dd{"" if f.get(key) else " class=unknown"}>{e(f.get(key) or "未提供")}</dd></div>' for name, key in FACTS)
    return f'<dl class="facts">{body}</dl>'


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


def footer(updated):
    if paths.DEMO and not paths.FAKE:
        return (f'<div class="footer"><p>這是學生期末專案，不是 591 官方網站。房源來自 591 租屋網，經授權使用，更新於 {e(updated)}，最新狀況以 591 頁面為準。'
                '預估行情與注意事項僅供參考，建議看房時逐項確認。你的收藏只會存在這個瀏覽器裡。</p></div>')
    if paths.FAKE:
        return ('<div class="footer"><p>示範版的房源皆為虛構，預估行情與注意事項僅供參考。你的收藏只會存在這個瀏覽器裡。'
                '照片來自 <a href="https://unsplash.com">Unsplash</a>，<a href="https://github.com/yuhsin-kung/RentWise/blob/main/demo/photos.txt">查看程式碼與攝影師名單</a>。</p></div>')
    return (f'<div class="footer"><p>房源來自 591 租屋網，更新於 {e(updated)}。系統提供的預估行情與注意事項僅供參考，建議看房時逐項確認。</p></div>')


def brand():
    """左上角的 Logo，點了回首頁。"""
    data = b64encode(LOGO_FILE.read_bytes()).decode()
    return f'<a class="brand" href="?"><img src="data:image/svg+xml;base64,{data}" alt="租得懂 RentWise"></a>'
