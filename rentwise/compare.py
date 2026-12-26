"""把幾間房源整理成並排的表格。只有能直接比大小的項目才標出最好的。"""

from rentwise import costs, risk, roommates, subsidy, ui
from rentwise.walk import SPEED


def money(value):
    return f"{value:,.0f} 元"


def best(values, lowest=True):
    """最好的是哪幾格。少於兩間有資料，或全部一樣，就不標。"""
    known = [v for v in values if v is not None]
    if len(known) < 2 or min(known) == max(known):
        return [False] * len(values)
    top = min(known) if lowest else max(known)
    return [v == top for v in values]


def surely(known, shown):
    """known 裡最低的才標；有一間因為費用沒寫而看起來更低時，分不出誰最省，就都不標。"""
    values = [v for v in known if v is not None]
    return best(known) if values and min(values) <= min(v for v in shown if v is not None) else [False] * len(known)


def yes_no(value, yes, no):
    return yes if value == 1 else no if value == 0 else None


def table(homes, ratings, warnings, settings=None):
    """回傳 [(分組, [(項目, [{text, tone, best}])])]。text 是 None 代表房東沒寫。"""
    def line(name, texts, marks=None, tones=None, label=""):
        marks, tones = marks or [False] * len(homes), tones or [""] * len(homes)
        return name, [{"text": t, "tone": c, "best": label if m else ""} for t, m, c in zip(texts, marks, tones)]

    def field(name, key):
        return line(name, [f.get(key) or None for f in homes])

    # 開價已經扣掉補助的，和別間的租金不能直接比
    fair = [None if f.get("after_subsidy") else f["rent"] for f in homes]
    pings = [f.get("ping") for f in homes]
    each = [r / p if r and p else None for r, p in zip(fair, pings)]
    walks = [None if f.get("walk_m") is None else max(1, round(f["walk_m"] / SPEED)) for f in homes]      # 比畫面上看得到的分鐘數
    verdicts = [ui.verdict(f, r) for f, r in zip(homes, ratings)]
    months = [costs.monthly(f, **(settings or {})) for f in homes]
    starts = [costs.move_in(f, m["people"]) for f, m in zip(homes, months)]
    # 有費用沒寫的，總額會偏低，不能拿來比誰便宜
    real = [None if f.get("after_subsidy") or m["silent"] else round(m["average"], -1) for f, m in zip(homes, months)]
    spend = [round(m["average"], -1) for m in months]
    each_person = lambda m: "每人 " if m["people"] > 1 else ""
    missing = lambda x: f"（未含{'、'.join(x['silent'])}）" if x["silent"] else ""
    grants = [f.get("subsidy") or subsidy.UNKNOWN for f in homes]
    after = [round(m["average"] - m["grant"], -1) if m["grant"] else None for m in months]
    ready = [round(s["total"], -1) for s in starts]
    known = [f.get("roommates_text") if f.get("roommates") not in (None, roommates.UNKNOWN) else None for f in homes]
    groups = [
        ("價錢", [
            line("租金", [money(f["rent"]) + ("（已扣補助）" if f.get("after_subsidy") else "") for f in homes], best(fair), label="最低"),
            line("與行情比較", [t for _, t in verdicts], tones=[t for t, _ in verdicts]),
            line("租補", [None if g == subsidy.UNKNOWN else g for g in grants], tones=["over" if g not in (subsidy.YES, subsidy.UNKNOWN) else "" for g in grants]),
            line("每月預估約", [each_person(m) + money(round(m["average"], -1)) + missing(m) for m in months], surely(real, spend), label="最低"),
            line("扣除全額租補後", [money(x) if x else "不適用" if g == subsidy.NO else "需另計" if g == subsidy.YES else None for x, g in zip(after, grants)], surely([None if m["silent"] else x for x, m in zip(after, months)], after), label="最低"),
            line("一年總花費", [each_person(m) + money(round(m["year"], -1)) + missing(m) for m in months], surely(real, spend), label="最低"),
            line("入住初期費用", [each_person(m) + money(x) + missing(s) for x, s, m in zip(ready, starts, months)], surely([None if s["silent"] or f.get("after_subsidy") else x for x, s, f in zip(ready, starts, homes)], ready), label="最少"),
            line("每坪租金", [money(x) if x else None for x in each], best([round(x) if x else None for x in each]), label="最低"),
            field("押金", "deposit"), field("管理費", "management_fee"), line("電費", [f.get("electric_fee") or costs.written(f).get("electric_fee") for f in homes]), line("水費", [f.get("water_fee") or costs.written(f).get("water_fee") for f in homes]), field("服務費", "service_fee")]),
        ("房屋條件", [
            line("房型", [f["kind"] for f in homes]),
            line("坪數", [ui.ping_text(p) if p else None for p in pings], best(pings, lowest=False), label="最大"),
            line("樓層", [ui.floor_text(f) for f in homes]),
            line("電梯", [yes_no(f.get("has_elevator"), "有", "沒有") for f in homes]),
            line("洗衣機", [yes_no(f.get("has_washer"), "有", "沒有") for f in homes]),
            line("陽台", [yes_no(f.get("has_balcony"), "有", None) for f in homes]),
            line("對外窗", [yes_no(f.get("has_window"), "有", "沒有") for f in homes])]),
        ("生活", [
            line("地點", [f["district"] for f in homes]),
            line("捷運", [ui.walk_text(f) for f in homes], best(walks), label="最近"),
            line("室友", known),
            line("開伙", [yes_no(f.get("can_cook"), "可以", "不可") for f in homes]),
            line("寵物", [yes_no(f.get("can_pet"), "可以", "不可") for f in homes]),
            line("性別限制", [f.get("only_for") for f in homes]),
            field("最短租期", "min_lease"), field("可遷入", "move_in")]),
        ("注意", [line("注意事項", ["、".join(w) or "刊登內容未見明顯風險" for w in warnings], tones=["over" if w else "" for w in warnings])]),
    ]
    # 大家都沒寫的項目不佔位置，統一列在下面
    kept = [(name, [x for x in lines if any(c["text"] for c in x[1])]) for name, lines in groups]
    silent = [x[0] for _, lines in groups for x in lines if not any(c["text"] for c in x[1])]
    return [(name, lines) for name, lines in kept if lines], silent


def warnings_of(f):
    found = risk.analyze(f["description"], f["title"], f).findings
    return [x.title for x in sorted(found, key=lambda x: -x.severity) if x.severity >= risk.MID]
