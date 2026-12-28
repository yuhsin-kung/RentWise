"""比較頁：先說哪一間最適合，再把 2～4 間並排。排名由 advise 計算，每一格的文字和「最省」由 compare.table 判斷。"""

from rentwise import advise, compare, costs, location, predict, subsidy, ui
from rentwise.social_housing import remind
from rentwise.ui import amount, e, number

CLOSE = 3                 # 前兩名差幾分以內，就說分數很接近
AXES = ["租金負擔", "空間", "通勤", "設備", "居住條件", "價格合理"]
# 已經放在上面的項目，不在「其他條件」重複
SHOWN = {"租金", "與行情比較", "租補", "每月預估約", "扣除全額租補後", "坪數", "注意事項", "地點", "房型"}
TAGS = {"最低": "最省"}


def names(homes):
    """每一間的短名字：最近的車站；同一站有兩間就加坪數，再一樣就加租金。"""
    out = [f"{f['walk_station'].removesuffix('站')}站" if f.get("walk_station") else f["district"] for f in homes]
    for more in (lambda f: ui.ping_text(f["ping"]) if f.get("ping") else "", lambda f: f"{number(f['rent'])} 元"):
        out = [f"{name} {more(f)}".strip() if out.count(name) > 1 else name for name, f in zip(out, homes)]
    return out


def life_score(f):
    """居住條件：可開伙、可養寵物、不限性別、有對外窗，各 25 分，沒寫算一半。"""
    half = lambda v: 25 if v == 1 else 0 if v == 0 else 12.5
    return round(half(f.get("can_cook")) + half(f.get("can_pet")) + (0 if f.get("only_for") else 25) + half(f.get("has_window")))


def fair_score(f, rating):
    """價格合理：在行情下緣以下 100 分，上緣 40 分，超過上緣三成 0 分。不能比的給一半。"""
    low, high = f.get("rent_low"), f.get("rent_high")
    if ui.verdict(f, rating)[0] == "none" or not low or not high or high <= low:
        return 50
    rent = f["rent"]
    return round(advise.between(rent, high * 1.3, high) * .4 if rent > high else 40 + advise.between(rent, high, low) * .6)


def six(x, rating):
    s = x["scores"]
    return dict(zip(AXES, (s["預算"], s["空間"], s["近捷運"], s["設備"], life_score(x["home"]), fair_score(x["home"], rating))))


def yearly(ranked, months):
    """每年總花費。有費用沒寫、或開價已扣補助的不能比，是 None。"""
    return [None if x["home"].get("after_subsidy") or m["silent"] else m["average"] * 12 for x, m in zip(ranked, months)]


def passed_over(x, ranked):
    """分數不比前面低，只因為超出預算三成以上才排到後面。畫面要說明，不然看起來像排錯。"""
    return x["far"] and any(not y["far"] and y["total"] <= x["total"] for y in ranked)


def over_title(ranked, short):
    """每一間都超出預算時的標題；有任何一間在預算內就回傳空字串。"""
    if not (over := advise.all_over(ranked)):
        return ""
    gaps, far = [x["gap"] for x in ranked], "遠" if all(x["far"] for x in ranked) else ""
    title = f"{'這' if len(ranked) == 1 else '兩三四'[len(ranked) - 2]}間{'都' if len(ranked) > 1 else ''}{far}超出預算"
    if len(ranked) == 1 or sum(round(g, -1) == round(over[1], -1) for g in gaps) > 1:          # 一樣多就不說誰比較少
        return title
    return f"{title}，{short[over[0] - 1]}超出{'較' if len(ranked) == 2 else '最'}少"


def headline(ranked, short, months):
    """(標題, 說明)。只說資料裡看得出來的優點。"""
    first, cells = ranked[0]["home"], [x["home"] for x in ranked]
    if all(x["far"] for x in ranked):
        return over_title(ranked, short), "先放寬條件，或到搜尋頁找預算內的房源。"
    def best(key, lowest=True):
        values = [f.get(key) if key != "walk_m" or f.get(key) is None else round(f[key] / ui.SPEED) for f in cells]
        marks = compare.best(values, lowest)
        return marks[0] and sum(marks) == 1          # 並列就不說「最」
    good, year = [], yearly(ranked, months)
    if first.get("commute") is not None and best("commute"):
        good.append(f"到{first['commute_to']}最快")
    elif first.get("commute") is None and best("walk_m"):
        good.append("離捷運站最近")
    if best("ping", lowest=False):
        good.append("空間最大")
    known = [y for y in year if y is not None]
    if year[0] is not None and len(known) > 1:
        i = year.index(max(known))
        if year[0] == min(known) and max(known) - year[0] >= 100:
            good.append(f"每年比{short[i]}那間省 {amount(max(known) - year[0])} 元")
    said = "，".join(good) + "。" if good else advise.plain_reason({**ranked[0], "good": ranked[0]["good"][:1]}) if ranked[0]["good"] else "五項評分加起來最高。" if ranked[0]["total"] == max(x["total"] for x in ranked) else "其他間超出預算太多，所以這間排在前面。"
    if len(ranked) > 1 and ranked[0]["total"] - ranked[1]["total"] <= CLOSE and not ranked[1]["far"]:
        said += "不過前兩名分數很接近，先看你在意哪一項。"
    if title := over_title(ranked, short):
        return title, f"綜合考量後，{short[0]}排在第一：{said}"
    return f"{short[0]}這間最適合你", said


def hidden_cost(ranked, short, months):
    """租金便宜，但加上水電和管理費後，便宜不到一半或反而更貴的那兩間。"""
    out, year = None, yearly(ranked, months)
    for i, a in enumerate(ranked):
        for j, b in enumerate(ranked):
            if year[i] is None or year[j] is None or months[i]["people"] != months[j]["people"]:
                continue
            rent = (b["home"]["rent"] - a["home"]["rent"]) / months[i]["people"]
            real = (year[j] - year[i]) / 12
            if rent >= 500 and real <= rent / 2 and (out is None or rent - real > out[0]):
                end = f"每月其實只便宜約 {amount(real)} 元" if real >= 10 else f"每月反而多約 {amount(-real)} 元" if real <= -10 else "每月其實差不多"
                out = rent - real, f"{short[i]}的租金比{short[j]}便宜 {number(rent)} 元，但加上水電和管理費，{end}。"
    return out[1] if out else ""


def line(label, cells, best=None, tag="", note="", css="", same=False):
    """一列。best：每一格是不是最好的，最好的才標 tag。"""
    body = ""
    for i, cell in enumerate(cells):
        top = best and best[i]
        # 寬畫面把標記接在數字後面；手機放到最下面，三個數字才會對齊
        body += (f'<div class="bcell bbest" role="cell" data-tag="{e(tag)}">{cell.replace("</p>", f"<em>{e(tag)}</em></p>", 1)}</div>' if top
                 else f'<div class="bcell" role="cell">{cell}</div>')
    return f'<div class="bline {css}{" same" if same else ""}" role="row"><div class="blabel" role="rowheader">{e(label)}{f"<small>{e(note)}</small>" if note else ""}</div>{body}</div>'


def big(value, unit):
    return f'<p class="bnum">{value}<small>{unit}</small></p>'


def spend(month, rent, top):
    other = month["average"] - rent
    silent = f"<br>尚未計入{e('、'.join(month['silent']))}" if month["silent"] else ""
    return (f'<div class="bbar" style="width:{month["average"] / top * 100:.1f}%"><i style="flex:{rent:.0f}"></i><i class="more" style="flex:{other:.0f}"></i></div>'
            f'<p class="bsub">租金 {number(rent)}<br>水電等 {amount(other)}{silent}</p>')


def against(f, rating):
    """小的行情尺，三段和詳細頁一樣。"""
    tone, text = ui.verdict(f, rating)
    text = text.replace("比預估範圍低約 ", "低 ").replace("比預估範圍高約 ", "高 ") if tone != "none" else "資料不足"
    said = f'<p class="verdict {tone}">{e(text)}</p>'
    middle = f.get("predicted_rent")
    if tone == "none" or not middle:
        return said
    at = lambda rent: min(96, max(4, (rent / middle - 1 + ui.SPAN) / (2 * ui.SPAN) * 100))
    a, b = at(f["rent_low"]), at(f["rent_high"])
    return (f'{said}<div class="brule {tone}"><i style="width:{a:.1f}%"></i><i style="width:{b - a:.1f}%"></i><i style="flex:1"></i><u style="left:{at(f["rent"]):.1f}%"></u></div>'
            f'<p class="bsub">預估範圍 <span>{number(f["rent_low"])}～</span><span>{number(f["rent_high"])}</span></p>')


def watch(x):
    f = x["home"]
    items = [w.replace("無電梯，需走樓梯至", "沒電梯，走到") for w in x["warnings"]] + [f["only_for"]] * bool(f.get("only_for"))
    if social := remind(f.get("social_housing")):
        items.append(social)
    if f.get("after_subsidy") and not any("補助" in w for w in items):
        items.append("開價已扣除補助")
    return "<ul>" + "".join(f"<li>{e(w)}</li>" for w in items) + "</ul>" if items else "<p>從刊登內容未找到明確提醒</p>"


def heads(ranked, short, kept, params):
    out = ""
    for i, (x, name) in enumerate(zip(ranked, short), 1):
        f = x["home"]
        out += (f'<div class="bhead" role="columnheader"><a href="{e(ui.link(params, id=f["id"]))}">{ui.photo(f, "1000x")}<b>{i}</b><strong>{e(name)}</strong></a>'
                f'<p class="bsub">{e(f["district"])}・{e(f["kind"])}</p><p class="bfit">適合度 <b>{x["total"]}</b></p>{f"<p class=bpast>{e(x["over"]).replace("超出預算", "超出預算太多（")}），排在後面</p>".replace("（ ", "（") if passed_over(x, ranked) else ui.level_mark(x)}{ui.changed(f, kept.get(f["id"]))}'
                f'<button type="button" class="bout" data-act="compare:{f["id"]}">移出比較</button></div>')
    return f'<div class="bheads" role="row"><div class="blabel"></div>{out}</div>'


def unknown(f):
    return f"<p>{location.WRONG if f.get('misplaced') else '無法估算'}</p>"


def table(ranked, short, months, groups, silent, ratings, kept, params):
    homes = [x["home"] for x in ranked]
    cells = {name: x for _, lines in groups for name, x in lines}
    marks = lambda name: [bool(c["best"]) for c in cells[name]] if name in cells else None
    rents = [f["rent"] / m["people"] for f, m in zip(homes, months)]
    top = max(m["average"] for m in months)
    each = "每人" if any(m["people"] > 1 for m in months) else ""
    out = line("每月總支出", [big(amount(m["average"]), "元") + spend(m, rent, top) for m, rent in zip(months, rents)], marks("每月預估約"), "最省", f"{each}租金加管理費、水電、瓦斯和網路")
    aid = []
    for f, m in zip(homes, months):
        status = {subsidy.YES: "註明可申請，金額另計", subsidy.UNKNOWN: "刊登未提及"}.get(f.get("subsidy") or subsidy.UNKNOWN, f.get("subsidy"))
        aid.append(big(amount(m["average"] - m["grant"]), "元") + f'<p class="bsub">每月補 {number(m["grant"])}</p>' if m["grant"] else f"<p>{e(status)}</p>")
    out += line("扣除租補後", aid, marks("扣除全額租補後"), "最省", "符合資格時，每月總支出扣掉補貼")
    out += line("和預估範圍比", [against(f, r) for f, r in zip(homes, ratings)])
    place = next((f["commute_to"] for f in homes if f.get("commute") is not None), "")
    if place:
        how = lambda f: "走路" if f["commute_how"] == "步行" else f"搭{f['commute_how']}"
        trip = [big(f"{f['commute']:.0f}", "分鐘") + f'<p class="bsub">{e(how(f))}</p>' if f.get("commute") is not None else unknown(f) for f in homes]
        out += line(f"到{place}", trip, compare.best([f.get("commute") for f in homes]), "最近")
    else:
        trip = [big(max(1, round(f["walk_m"] / ui.SPEED)), "分鐘") + f'<p class="bsub">走到{e(f["walk_station"])}站</p>' if f.get("walk_m") is not None else unknown(f) for f in homes]
        out += line("到捷運站", trip, marks("捷運"), "最近")
    out += line("空間", [big(f"{f['ping']:g}", "坪") if f.get("ping") else "<p>未提供</p>" for f in homes], marks("坪數"), "最大")
    out += line("要注意的事", [watch(x) for x in ranked])
    skip = SHOWN if place else SHOWN | {"捷運"}
    rest = [(name, c) for _, lines in groups for name, c in lines if name not in skip]
    small = "".join(line(name, [f'<p class="{x["tone"]}">{e(x["text"] or "未提供")}</p>' for x in c], [bool(x["best"]) for x in c], next((TAGS.get(x["best"], x["best"]) for x in c if x["best"]), ""),
                         same=len({x["text"] for x in c}) == 1) for name, c in rest)
    gone = [x for x in silent if x not in skip]
    small += f'<p class="bsub">這幾間的刊登都未說明：{e("、".join(gone))}</p>' if gone else ""
    more = f'<details class="bmore"><summary>其他條件（{len(rest)} 項）</summary><label class="btick"><input type="checkbox">只看有差異的項目</label>{small}</details>'
    charts = [f'<p class="bname">{e(name)}</p>{ui.radar(six(x, r))}' for x, name, r in zip(ranked, short, ratings)]
    return (f'<div class="board" style="--n:{len(homes)}" role="table" aria-label="{len(homes)} 間房源比較">{heads(ranked, short, kept, params)}{out}{more}'
            f'{line("六項評分", charts, note="越往外，分數越高", css="bsix")}</div>')


def note(ranked, short, months, said, reasons, swaps=()):
    """怎麼選：系統算出來的先說，AI 寫的接在後面，每一間的提醒一定會列。"""
    fill = lambda text: ui.place_codes(text, short)
    hidden = hidden_cost(ranked, short, months)
    top = (f"<p>{e(hidden)}</p>" if hidden else "") + ui.said_top(ranked, said, fill, short)
    ids = {x["home"]["id"]: name for x, name in zip(ranked, short)}
    groups = {}
    for mode, n in swaps:
        groups.setdefault(ids[n], []).append(mode.removesuffix("優先"))
    top += f'<p>{"；".join(f"最在意{e("或".join(modes))}的話，改選{e(name)}" for name, modes in groups.items())}。</p>' if groups else ""
    items = ""
    for i, (name, (good, check)) in enumerate(zip(short, reasons)):
        own = said and said["homes"].get("ABCD"[i:i + 1])
        items += f'<li><h4>{e(name)}</h4><p>{fill(own) if own else e(good)}</p>{f"<p class=watch><b>先確認</b>{e(check)}</p>" if check else ""}</li>'
    return f'<div class="bnote">{top}<ul>{items}</ul></div>'
