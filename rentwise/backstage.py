"""RentWise Insights 租屋數據研究中心（大數據課期末）。從找房網站右上角的「數據研究」進來，公開版沒有。

五頁主要分析加上附錄。每頁共用的研究問題、資料來源和主要發現在 frame.py。
"""

import json
from functools import partial

import pandas as pd
import streamlit as st

from rentwise import activity, camera, conditions, effects, emotion, findings, frame, groups, insights, journey, market, marketing, paths, reader, segments, store, strategy, ui
from rentwise.findings import HAPPY, SAME, UNHAPPY
from rentwise.market import CONFIG, INK, LIGHT, LINE, MAIN, SOFT, _figure
from rentwise.marketing import REAL, SIMULATED
from rentwise.showcase import bars

SOURCES = {"模擬": SIMULATED, "真人": REAL}
COLORS = ["#2b6cb0", "#e39a2d", "#2f9e6e", "#a8457f"]      # 檢查過色盲也分得出來；超過四群時其餘用灰色，靠名稱分
OTHER = "#8a97a5"
BLUES = [[0, "#f3f7fb"], [.5, "#8fb0d1"], [1, MAIN]]
# 畫面上的說法。資料庫和分群報告裡的名稱不變，存過的分群結果才對得起來
GROUP_SAID = {"高預算大坪數": "預算和坪數較高", "低預算小坪數": "預算和坪數較低", "重視電梯陽台": "常看有電梯陽台", "不挑電梯陽台": "較少看電梯陽台", "找可養寵物": "常看可養寵物房源", "不養寵物": "較少看可養寵物房源", "離捷運遠也看": "常看離捷運較遠房源", "要離捷運近": "常看近捷運房源",
              "看得仔細": "瀏覽時間較長", "看得快": "瀏覽時間較短", "常收藏比較": "較常收藏和比較", "少收藏比較": "較少收藏和比較"}
ANY_AREA, ANY_RENT = "全部地區", "全部租金"
BAND_COLORS = {"高於預估範圍": "#a63d17", "在預估範圍內": MAIN, "低於預估範圍": "#1f6b45"}
MOOD_COLORS = {HAPPY: (MAIN, "#fff"), SAME: ("#d5dfe9", INK), UNHAPPY: ("#dda27f", INK)}
KEPT = ["bo_group_pick", "bo_study", "bo_source", "bo_period", "bo_area", "bo_rent", "bo_group"]       # 換頁後要記得的選擇。找房那邊也有叫 rent 的元件，所以加上 bo_ 分開


@st.cache_data(show_spinner="正在讀取房源", max_entries=1)
def homes(path, changed):
    return marketing.homes(path)[["id", "district", "kind", "walk_m", *insights.EQUIPMENT.values()]]


@st.cache_data(show_spinner="正在讀取使用紀錄", max_entries=2)
def records(source, path, changed):
    return insights.load(source)


def report(source, clusters):
    """分群報告。和資料庫裡的分群不是同一次算的就不用，免得圖和人數對不起來。"""
    if clusters.empty or not paths.CLUSTERS_FILE.exists():
        return None
    out = json.loads(paths.CLUSTERS_FILE.read_text(encoding="utf-8"))
    return out if out["來源"] == source and out["計算時間"] == clusters["run_at"].iloc[0] else None


def worded(name):
    """分群名稱換成行為的描述，避免看起來像固定的個性。"""
    return "、".join(GROUP_SAID.get(x, x) for x in name.split("、"))


def looks(groups):
    """{群的編號: (短名稱, 顏色)}"""
    return {n: (worded(name), COLORS[i] if i < len(COLORS) else OTHER) for i, (n, name) in enumerate(insights.short_names(groups).items())}


# ---------- 畫面零件 ----------

def head(said="", used=None, label="主要發現", note=""):
    """研究問題、資料來源和主要發現。使用者資料的頁面可以切換模擬和真人。還沒有結果時 label 寫目前狀態。"""
    here = st.session_state["bo_page"]
    page, question, kind = TITLES[here]
    switch = partial(st.segmented_control, "資料來源", list(SOURCES), key="bo_source", required=True, label_visibility="collapsed", format_func=lambda x: {"模擬": "模擬使用者", "真人": "真人研究"}[x])
    frame.top(page, question, SOURCES[st.session_state["bo_source"]] if kind == BOTH else kind, switch if kind == BOTH else None, used, note)
    if said:
        frame.finding(said, label=label)


def title(text, note=""):
    st.html(f"<h2>{ui.e(text)}</h2>" + (f'<p class="note">{ui.e(note)}</p>' if note else ""))


def quiet(text):
    st.html(f'<p class="quiet">{ui.e(text)}</p>')


def key(items):
    st.html('<p class="key">' + "".join(f'<span><i style="background:{color}"></i>{ui.e(name)}</span>' for name, color in items) + "</p>")


def chart(figure, name):
    st.plotly_chart(figure, theme=None, config=CONFIG, key=name)


def heat(z, columns, rows, text, height, scale=BLUES, low=0, high=None, tip="%{y}・%{x}：%{text}<extra></extra>", write=True):
    """格子圖。格子夠深時字用白的。"""
    high = high or max(1, z.max())
    fig = _figure(height, l=4, r=4, t=30, b=4)
    fig.add_heatmap(z=z, x=columns, y=rows, colorscale=scale, zmin=low, zmax=high, xgap=2, ygap=2, showscale=False, text=text, hovertemplate=tip)
    fig.update_xaxes(side="top", tickangle=0, type="category", ticks="")
    fig.update_yaxes(autorange="reversed", type="category", ticks="", ticksuffix="  ", tickfont=dict(color=INK, size=14))
    for i, row in enumerate(rows if write else []):
        for j, column in enumerate(columns):
            dark = abs(z[i][j] - (low + high) / 2) > .34 * (high - low) if low < 0 else z[i][j] > .55 * high
            fig.add_annotation(x=column, y=row, text=text[i][j], showarrow=False, font=dict(size=14, color="#fff" if dark else INK))
    return fig


def table(columns, rows):
    """rows 每列是 (名稱, 人數文字, 長條 0 到 100, 說明)。"""
    lines = "".join(f'<tr><td><b>{ui.e(a)}</b></td><td class="n">{b}</td><td class="b"><i style="width:{c:.0f}%"></i></td><td>{ui.e(d)}</td></tr>' for a, b, c, d in rows)
    st.html(f'<table class="seg"><tr><th>{columns[0]}</th><th>{columns[1]}</th><th class="b"></th><th>{columns[2]}</th></tr>{lines}</table>')


# ---------- 篩選 ----------

def filters(data, places, names):
    """期間、地區、租金、族群。回傳 (這段, 前一段, 期間開始, 結束)。"""
    events, clusters = data["events"], data["customer_clusters"]
    with st.container(horizontal=True, key="filters"):
        period = st.selectbox("期間", [insights.RECENT, insights.ALL], key="bo_period")
        area = st.selectbox("地區", [ANY_AREA, *sorted(places["district"].unique())], key="bo_area")
        rent = st.selectbox("租金", [ANY_RENT, *insights.RENTS], key="bo_rent")
        if st.session_state.get("bo_group") not in names:          # 換成沒有分群的來源時，原本選的族群不存在
            st.session_state["bo_group"] = 0
        group = st.selectbox("族群", [0, *names], format_func=lambda x: names[x][0] if x else "全部族群", key="bo_group")
    end = events["day"].max()
    start = events["day"].min() if period == insights.ALL else end - pd.Timedelta(days=insights.DAYS - 1)
    chosen = insights.among(events, places, None if area == ANY_AREA else area, None if rent == ANY_RENT else rent, clusters.loc[clusters["cluster"] == group, "user_id"] if group else None)
    return *insights.window(chosen, end, period), start, end


def everyone():
    """真人的全部紀錄。"""
    return records(REAL, str(paths.MARKETING_DB), paths.MARKETING_DB.stat().st_mtime if paths.MARKETING_DB.exists() else 0)


def opened():
    """目前選的來源和它的資料。還沒有資料就說明怎麼產生，回傳 None。"""
    source = SOURCES[st.session_state["bo_source"]]
    data = records(source, str(paths.MARKETING_DB), paths.MARKETING_DB.stat().st_mtime if paths.MARKETING_DB.exists() else 0)
    if not data["events"].empty:
        return source, data
    if source == REAL:
        head("還沒有真人資料", label="目前狀態")
        quiet("體驗者同意參加並開始使用後，這裡會顯示結果。目前可以先切換到「模擬」。")
    else:
        head("還沒有模擬資料", label="目前狀態")
        quiet("請先執行 uv run python -m rentwise.simulate，再執行 uv run python -m rentwise.segments。")
    return None


def places():
    return homes(paths.APP_DB, paths.APP_DB.stat().st_mtime)


def group_names(source, data):
    kept = report(source, data["customer_clusters"])
    return looks(kept["各群"]) if kept else {}


# ---------- 市場條件分析 ----------

@st.cache_data(show_spinner="正在整理房源條件", max_entries=1)
def market_data(path, changed):
    return conditions.build(store.ready(path), path)


def conditions_page():
    """只用真實房源。主要發現會跟著條件改變，所以和圖表一起在瀏覽器裡算。"""
    data = market_data(paths.APP_DB, store.version(paths.APP_DB))
    used, listed = len(data["homes"]["r"]), data["repeats"]["shown"]
    head(used=used, note=f"網站共收錄 {listed:,} 則房源。本頁排除已確認的社會住宅及開價已扣除補助的 {listed - used:,} 則刊登，共納入 {used:,} 則進行市場分析。")
    frame.charts("conditions", data)
    insight("conditions", data)


# ---------- 使用者行為、分群、活躍度 ----------

def progress_table(people):
    """真人每一位做到哪一步。"""
    def cell(count, full):
        return f"<td>{count} 間</td>" if count >= full else f'<td class="no">{f"{count}／{full} 間" if count else "未開始"}</td>'
    rows = ""
    for code, x in people.iterrows():
        rated = f'<td>{x["rated"]} 間{"" if x["three"] else "，只比較 A 和 B"}</td>' if x["done"] else cell(x["rated"], int(x["of"]) if x["rated"] and x["of"] else 9)
        rows += f'<tr><td><b>{ui.e(code)}</b></td>{cell(x["homes"], segments.FEWEST_HOMES)}<td{"" if x["explored"] else ' class="no"'}>{"完成" if x["explored"] else "未完成"}</td>{cell(x["toured"], findings.TOURED)}<td>{"有紀錄" if x["camera"] else "無紀錄"}</td>{rated}</tr>'
    title("每位體驗者的進度", "目標 20 位，至少 5 位。沒有足夠表情資料的人，只比較 A 和 B 兩種推薦。")
    st.html(f'<div class="wrap"><table class="grid"><tr><th>代號</th><th>自由找房</th><th>你有多懂租</th><th>舊版看房研究</th><th>表情統計</th><th>推薦評分</th></tr>{rows}</table></div>')


@st.cache_data(show_spinner="正在整理找房紀錄", max_entries=2)
def journey_data(source, path, changed, homes_path, homes_changed, names):
    """使用者行為總覽的全部數字。房源和行政區順序用市場條件分析同一份，兩頁的間數才會一樣。"""
    data, wide = records(source, path, changed), market_data(homes_path, homes_changed)
    order, fair = [x["n"] for x in wide["areas"]], market.fair(store.ready(homes_path))
    fair = fair[fair["district"].isin(order) & fair["kind"].isin(marketing.KINDS)]
    return journey.build(data, places(), fair, order, names, ["all"] if source == REAL else list(journey.PERIODS)) | {"market": {k: wide["scenarios"][k] for k in ("all", "rows")}, "real": source == REAL}


def overview():
    """切換期間和族群都在瀏覽器裡，所以主要發現也在那裡寫。真人不到 5 位時，只列操作人數。"""
    people = None
    if SOURCES[st.session_state["bo_source"]] == REAL and not (data := everyone())["users"].empty:
        people, used = findings.progress(data), data["events"]["user_id"].nunique()
        said = f"{len(people)} 位體驗者，{people['done'].sum()} 位完成三個步驟"
        if used >= journey.FEWEST_PEOPLE:
            head()
        else:
            head(said, label="目前狀態")
            progress_table(people)
            title("各項操作人數", f"目前 {used} 位有找房紀錄，滿 {journey.FEWEST_PEOPLE} 位才計算比例。")
            did = data["events"].groupby("action")["user_id"].nunique()
            st.html('<ul class="did">' + "".join(f"<li>{name}<b>{did.get(action, 0)} 位</b></li>" for name, action in journey.FLOW.items()) + "</ul>")
            return
    elif not opened():
        return
    else:
        head()
    source = SOURCES[st.session_state["bo_source"]]
    changed = paths.MARKETING_DB.stat().st_mtime
    data = records(source, str(paths.MARKETING_DB), changed)
    names = {n: name for n, (name, _) in group_names(source, data).items()}
    trips = journey_data(source, str(paths.MARKETING_DB), changed, paths.APP_DB, store.version(paths.APP_DB), names)
    frame.charts("overview", trips)
    if people is not None:
        title(said)
        progress_table(people)
    insight("overview", None if source == REAL else trips, source == REAL)


def equipment_chart(rates, say="{:.1f}", unit="%"):
    """有和沒有各一個點，數字寫在外側。"""
    fig = _figure(24 + 52 * len(rates), l=4, r=20, t=8, b=8)
    for name, (without, have) in rates.items():
        fig.add_scatter(x=[without, have], y=[name, name], mode="lines", line=dict(color=LIGHT, width=3), hoverinfo="skip")
    for i, (color, which) in enumerate([("#8fa9c4", "沒有或未註明"), (MAIN, "有")]):
        other = [v[1 - i] for v in rates.values()]
        mine = [v[i] for v in rates.values()]
        fig.add_scatter(x=mine, y=list(rates), mode="markers+text", marker=dict(size=13, color=color), text=[say.format(v).replace("+0", "0") if v == 0 else say.format(v) for v in mine], textposition=["middle right" if a > b or a == b and i else "middle left" for a, b in zip(mine, other)],
                        textfont=dict(size=14, color=INK), cliponaxis=False, hovertemplate="%{y}" + which + "：%{x:.1f}" + unit + "<extra></extra>")
    every = [x for v in rates.values() for x in v]
    room = max(.5, (max(every) - min(every)) * .25)
    fig.update_xaxes(range=[min(every) - room, max(every) + room], visible=False)
    fig.update_yaxes(autorange="reversed", ticksuffix="  ", tickfont=dict(size=15, color=INK))
    return fig


def behaviour():
    got = opened()
    if not got:
        return
    source, data = got
    spot, names = places(), group_names(source, data)
    top = st.container(key="top")
    now, _, _, _ = filters(data, spot, names)
    with top:
        if now.empty:
            head()
        else:
            seen, when = insights.pairs(now, spot), insights.hours(now)
            busiest = int(when.sum(axis=0).argmax()) * 2
            equipment = insights.by_equipment(seen)
            liked = [n for n, (without, have) in equipment.items() if have - without >= 1][:2]
            head(f"{insights.between(busiest, busiest + 2)}造訪最多" + (f"，有{'、有'.join(liked)}的房源收藏率較高" if liked else ""))
    if now.empty:
        quiet("這些條件下沒有使用紀錄，換個條件試試。")
        return
    few = f"瀏覽紀錄不到 {insights.FEWEST} 筆，暫時無法計算可靠的比例。"
    left, right = st.columns(2, gap="large")
    with left:
        title("各租金區間的收藏率", "每人看過的每間房源算一筆，計算其中有收藏的比例")
        rates = insights.by_rent(seen)
        if rates:
            chart(bars(rates, rates.values(), [f"{v:.1f}%" for v in rates.values()], [v == max(rates.values()) for v in rates.values()], "收藏率"), "rents")
        else:
            quiet(few)
    with right:
        title("有無設備的收藏率", "收藏率（%）。未註明的不代表沒有。")
        if equipment:
            key([("沒有或未註明", "#8fa9c4"), ("有", MAIN)])
            chart(equipment_chart(equipment), "equipment")
        else:
            quiet(few)
    left, right = st.columns([1.75, 1], gap="large")
    with left:
        title("各時段的造訪次數", "依每次造訪的開始時間計算，顏色越深，次數越多")
        hours = [f"{2 * i}–{2 * i + 2}" for i in range(12)]
        fig = heat(when, hours, insights.WEEK, when, 300, tip="%{y} %{x} 點：%{z} 次造訪<extra></extra>", write=False)
        fig.update_xaxes(tickvals=hours[::2])
        chart(fig, "when")
    with right:
        title("看過 AI 避雷與收藏率", "原本就有興趣的房源也較可能被查看，所以不能說是避雷造成的。")
        looked, not_yet = insights.by_risk(seen)
        if None in (looked, not_yet):
            quiet(few)
        else:
            chart(bars(["看過 AI 避雷", "沒看過"], [looked, not_yet], [f"{looked:.1f}%", f"{not_yet:.1f}%"], [True, False], "收藏率"), "risk")


def enough_people(data):
    """看過夠多不同房源的有幾人。"""
    seen = data["events"][data["events"]["action"] == "click"].groupby("user_id")["listing_id"].nunique()
    return int((seen >= segments.FEWEST_HOMES).sum())


@st.cache_data(show_spinner="正在整理分群結果", max_entries=2)
def groups_data(source, path, changed, homes_path, homes_changed, kept, names):
    """租屋族群分析的全部數字。找房困難直接用使用者行為總覽算好的，兩頁才會一樣。"""
    trips = journey_data(source, path, changed, homes_path, homes_changed, {n: name for n, (name, _) in names.items()})["parts"]
    axes = [[worded(x) for x in insights.ends({k: v[i] for k, v in kept["PCA權重"].items()})] for i in (0, 1)]
    return groups.build(records(source, path, changed), marketing.homes(homes_path), market.fair(store.ready(homes_path)), kept, names, trips, axes)


def groups_page():
    got = opened()
    if not got:
        return
    source, data = got
    kept = report(source, data["customer_clusters"])
    if not kept:
        head("還沒有分群結果", label="目前狀態")
        quiet("請先執行 uv run python -m rentwise.segments。" if source == SIMULATED else f"需要 {segments.FEWEST_PEOPLE} 位看過至少 {segments.FEWEST_HOMES} 間房源的真人，目前還缺 {max(0, segments.FEWEST_PEOPLE - enough_people(data))} 位。達到人數後，仍需檢查分群是否穩定。")
        return
    head()
    made = groups_data(source, str(paths.MARKETING_DB), paths.MARKETING_DB.stat().st_mtime, paths.APP_DB, store.version(paths.APP_DB), kept, looks(kept["各群"]))
    frame.charts("groups", made)
    insight("groups", None if source == REAL else made, source == REAL)


@st.cache_data(show_spinner="正在計算活躍度", max_entries=2)
def activity_data(source, path, changed, homes_path, homes_changed, names):
    """活躍度分析的全部數字。房源和市場條件分析同一份。"""
    order, fair = [x["n"] for x in market_data(homes_path, homes_changed)["areas"]], market.fair(store.ready(homes_path))
    return activity.build(records(source, path, changed), fair[fair["district"].isin(order) & fair["kind"].isin(marketing.KINDS)], names) | {"real": source == REAL}


def value_page():
    got = opened()
    if not got:
        return
    source, data = got
    days, many = activity.enough(data)
    if days < activity.FEWEST_DAYS or many < activity.FEWEST_PEOPLE:
        head(f"目前有 {many} 位使用者、{days} 天的紀錄，還不能分析活躍度", label="目前狀態")
        quiet(f"至少需要 {activity.FEWEST_PEOPLE} 位使用者和 {activity.FEWEST_DAYS} 天的紀錄。短期測試時，每個人都是最近才使用，看不出誰已經停止找房。")
        return
    head()
    kept = report(source, data["customer_clusters"])
    made = activity_data(source, str(paths.MARKETING_DB), paths.MARKETING_DB.stat().st_mtime, paths.APP_DB, store.version(paths.APP_DB), looks(kept["各群"]) if kept else {})
    frame.charts("activity", made)
    insight("value", None if source == REAL else made, source == REAL)


def emotion_page():
    head()
    st.html('<p class="sim">此頁不保存研究紀錄。要參加研究，請前往<a href="./?page=explore">你有多懂租？</a></p>')
    if not emotion.ready():
        quiet("還沒有表情模型，請先執行 uv run python -m rentwise.emotion。")
        return
    if not camera.agreed("我同意，開始體驗"):
        return
    left, right = st.columns([1.75, 1], gap="large")
    with right:
        watch, playing = camera.camera()
        st.html('<p class="note">影像由這台電腦處理，不保存照片或影片。數值是模型分類分數，不代表心情。</p>')
    with left:
        camera.trial(watch, playing)


def few_people(what, need):
    """資料還不夠的頁面：說明缺什麼、之後會看到什麼。"""
    head()
    st.html(f'<div class="empty"><h2>目前資料不足</h2><p>{ui.e(need)}</p><h3>資料足夠後會顯示</h3><ul>' + "".join(f"<li>{ui.e(x)}</li>" for x in what) + "</ul></div>")


def slope_chart(lines):
    """三種價位在三個階段的平均評分，名稱寫在線的右邊。"""
    fig = _figure(290, l=4, r=118, t=12, b=4)
    ends = sorted(lines, key=lambda k: lines[k][-1])
    height, place = 240 / 4.3, {}
    for k in ends:              # 分數太接近時，把名稱上下錯開
        low = max(place.values(), default=-1e9) + 20
        place[k] = max((lines[k][-1] - 1) * height, low)
    over = max(0, max(place.values()) - 240)
    for name, values in lines.items():
        fig.add_scatter(x=["照片", "開價", "預估租金"], y=values, mode="lines+markers", line=dict(color=BAND_COLORS[name], width=2.5), marker=dict(size=9), cliponaxis=False, hovertemplate=name + "，看%{x}後：%{y:.1f} 分<extra></extra>")
        fig.add_annotation(x=1, xref="paper", y=values[-1], text=f"{name.removesuffix('範圍')} {values[-1]:.1f}", showarrow=False, xanchor="left", xshift=10, yshift=place[name] - over - (values[-1] - 1) * height, font=dict(size=14, color=INK))
    fig.update_xaxes(range=[-.12, 2.05], tickfont=dict(size=14, color=SOFT))
    fig.update_yaxes(range=[.7, 5], tickvals=[1, 2, 3, 4, 5], ticksuffix=" 分", showgrid=True, gridcolor=LINE)
    return fig


def split_bars(table):
    """自評 × 表情的次數，每列拉成一樣長。"""
    key([(name, color) for name, (color, _) in MOOD_COLORS.items()])
    rows = ""
    for said, line in table.iterrows():
        if line.sum():
            rows += f"<div><span>自評{said}</span><p>" + "".join(f'<i style="flex:{v};background:{MOOD_COLORS[name][0]};color:{MOOD_COLORS[name][1]}">{v}</i>' for name, v in line.items() if v) + "</p></div>"
    st.html(f'<div class="split">{rows}</div>')


def mood_homes_page():
    data = everyone()
    seen = findings.priced(data["experiments"])
    lines = findings.reveal(seen)
    if not lines:
        few_people(["看到開價和預估租金後，評分如何變化", "不同採光、裝潢、陽台和電梯條件下的開心類別分數", "表情分數和本人評分的吻合比例"], f"每種價位至少需要 {findings.FEWEST} 次評分，目前共 {len(seen)} 次。這裡只計算舊版看房研究，不含「你有多懂租？」的回合，也不會用模擬資料代替。")
        return
    most, people = findings.biggest_change(lines), seen["user_id"].nunique()
    head(f"舊版看房研究：開價{most[0]}的房源，評分{'下降' if most[1] < 0 else '上升'}最多" if most else "舊版看房研究：看完價格後，評分變化不大")
    st.html(f'<p class="sim">真人資料：{people} 位體驗者、{len(seen)} 次看房，不含「你有多懂租？」的回合。人數較少，僅供初步觀察。每個人都先看照片再看價格，變化也可能來自觀看順序。</p>')
    felt = findings.with_moods(seen, data["emotion_logs"])
    few = f"可用的表情資料不足，目前 {len(felt)} 次。"
    left, right = st.columns(2, gap="large")
    with left:
        title("看完價格後，評分如何變化", "平均評分，滿分 5 分")
        chart(slope_chart(lines), "reveal")
    with right:
        title("不同條件下的開心類別分數", "只看照片時，和自己 5 秒基準相差的百分點，不代表因果關係")
        if looks := findings.by_look(felt):
            key([("沒有或未註明", "#8fa9c4"), ("有", MAIN)])
            chart(equipment_chart({k: tuple(round(x) + 0 for x in v) for k, v in looks.items()}, "{:+.0f}", " 個百分點"), "looks")
            st.html('<p class="note">採光和新裝潢依刊登文字判斷，未經實地確認。</p>')
        else:
            quiet(few)
    left, right = st.columns(2, gap="large")
    with left:
        if len(felt) >= findings.FEWEST:
            table, same, total = findings.agreement(felt)
            title(f"表情分數和本人評分，{total} 次中有 {same} 次吻合", "依本研究的分類規則計算，不是模型準確率。格內是次數，結果以本人評分為準。")
            split_bars(table)
        else:
            title("表情分數和本人評分的吻合比例")
            quiet(few)
    with right:
        title("看照片時的表情分數與收藏意願", "最後勾選收藏的比例。兩者同時出現，不代表表情造成收藏。")
        if saves := findings.save_by_mood(felt):
            chart(bars(saves, saves.values(), [f"{v:.0f}%" for v in saves.values()], [True] * len(saves), "想收藏"), "saves")
        else:
            quiet(few)


# ---------- 推薦成效研究 ----------

@st.cache_data(show_spinner="正在整理研究結果", max_entries=1)
def study_data(path, changed):
    return effects.build(effects.load(REAL)) | {"real": True}


@st.cache_data(show_spinner=False, max_entries=1)
def rehearsal_data(path, changed):
    return json.loads(paths.REHEARSAL_FILE.read_text(encoding="utf-8"))


def trial_page():
    """真人研究和模擬演練分開看，一定先看到真人的。演練只用來檢查方法，不是研究結果。"""
    st.session_state.setdefault("bo_study", REAL)
    page, question, _ = TITLES["trial"]
    real = st.session_state["bo_study"] == REAL
    made = None if real or not paths.REHEARSAL_FILE.exists() else rehearsal_data(str(paths.REHEARSAL_FILE), paths.REHEARSAL_FILE.stat().st_mtime)
    switch = partial(st.segmented_control, "資料來源", [REAL, SIMULATED], key="bo_study", required=True, label_visibility="collapsed", format_func=lambda x: {REAL: "真人研究", SIMULATED: "模擬演練"}[x])
    frame.top(page, question, REAL if real else SIMULATED, switch, made["people"] if made else None, "這裡是推薦研究的演練，評分和表情由程式產生，不是研究結果。" if made else "")
    if real:
        found = study_data(str(paths.MARKETING_DB), paths.MARKETING_DB.stat().st_mtime if paths.MARKETING_DB.exists() else 0)
        frame.charts("trial", found)
        insight("trial", found, real=True)
    elif made:
        frame.charts("trial", made)
        insight("trial", made)
    else:
        frame.finding("還沒有演練資料", label="目前狀態")
        quiet("請先執行 uv run python -m rentwise.rehearsal。")


# ---------- 名詞說明 ----------

MEDIAN = ("中位數", "把所有數字由小到大排列，排在正中間的那一個。不容易被少數特別大或特別小的數字影響。")
POINTS = ("百分點", "兩個百分比相減的差距。例如從 40% 到 47%，是增加 7 個百分點。")
TERMS = {
    "overview": [MEDIAN, POINTS, ("收藏率", "看過的房源中，有多少比例被收藏。同一個人看過的同一間只算一次。"), ("一種搜尋", "同一個人用相同條件搜尋很多次，只算一種。")],
    "groups": [("K-Means 分群", "把看房習慣相近的人自動分成一組的方法。要分成幾組由研究者決定，所以需要第 2、3 步來選擇。"), ("標準差", "數字分散的程度。圖上的 ＋1，代表比全體平均多出 1 個標準差；數字離 0 越遠，這一群越特別。"),
               ("手肘法", "群數越多，同群的人會越相似，但改善會越來越小。從改善開始變慢的地方選擇群數。"), ("輪廓係數", "檢查各群分得清不清楚，介於 −1 到 1。越接近 1，同群越相近、不同群差得越遠；接近 0 代表各群重疊。"),
               ("PCA", "把 10 項特徵濃縮成 2 個方向，才能畫在平面上。濃縮時會少掉一部分資訊。"), ("調整蘭德指數", "比較兩種分組方式有多相似。1 代表完全一樣，0 代表和隨機分組差不多。"), POINTS],
    "value": [("RFM", "原本是零售業整理顧客的方法，看最近一次消費（R）、消費次數（F）和金額（M）。這裡改成最近一次看房、看房天數和租金預算。"), MEDIAN, POINTS, ("退回 30 天前驗證", "假裝今天是 30 天前，只用當時的紀錄評分，再看後來誰真的回來看房。")],
    "conditions": [MEDIAN, ("中間一半房源", "由小到大排列後，去掉最小和最大的各四分之一，剩下的範圍。"), ("一種情境", "一組搜尋條件，例如「板橋區、15,000 元以內、要有電梯」。"), ("占比", "符合條件的間數，除以同一範圍的總間數。")],
    "trial": [("A、B、C 三種推薦", "A 從符合條件的房源中隨機抽取；B 再參考偏好與行為；C 比 B 多參考看照片時的表情。"), ("95% 區間", "也叫 95% 信賴區間。用目前的參與者估計，真正的平均差距可能落在哪個範圍。範圍包含 0，代表還看不出穩定的差異。滿 20 位才呈現，是本研究事先設定的門檻。"),
              ("吻合程度", "每次拿兩間比較，模型排在前面的，剛好也是本人評分較高的比例。50% 代表和隨機一樣。"), ("打亂對照", "把表情隨機分給其他房源再算一次。如果打亂後結果差不多，就不能說是表情的幫助。"), POINTS]}


def terms(page):
    st.html('<details class="terms"><summary>名詞說明</summary><dl>' + "".join(f"<div><dt>{k}</dt><dd>{v}</dd></div>" for k, v in TERMS[page]) + "</dl></details>")


# ---------- AI 數據洞察 ----------

def told(parts, given=None):
    """三件事，各列幾句。given 是依據的數據，有的話每一句都能點開看。"""
    out = ""
    for part, name in reader.PARTS.items():
        lines = ""
        for line in parts[part]:
            text, used = (line, []) if isinstance(line, str) else line
            proof = "".join(f'<p><b class="kind {given[n - 1][0]}">{reader.KINDS[given[n - 1][0]]}</b>{ui.e(given[n - 1][1])}</p>' for n in used)
            lines += f"<li>{ui.e(text)}{f'<details><summary>查看依據的數據</summary>{proof}</details>' if proof else ''}</li>"
        out += f"<div><h3>{name}</h3>{f'<ul>{lines}</ul>' if lines else '<p class="note">這部分沒有通過數據檢查，因此不顯示。</p>'}</div>"
    st.html(f'<div class="reading">{out}</div>')


# 上方可以改條件、洞察卻不會跟著變的頁面，要在標題下面直接說
FIXED = {"overview": "本段洞察依預設分析條件（近 30 天、全部使用者）產生，不會隨上方篩選條件變動。",
         "conditions": "本段洞察依預設分析條件（頁面一開始的範例條件和固定試算）產生，不會隨上方篩選條件變動。"}


def insight(page, data=None, real=False):
    """每一頁最後的 AI 數據洞察。這一塊出錯時，不能影響前面的圖表。data 是這一頁算好的數據。"""
    terms(page)
    with st.container(key="insight"):
        if real:
            st.html('<h2>數據洞察</h2><p class="soft">真人研究的統計不會傳送給 Gemini。' + ("以下由程式依算好的結果整理。" if data else "請直接參考上方的圖表和說明。") + "</p>")
            if data:
                told(reader.by_rule(data))
            return
        try:
            given = reader.facts(page, data)
        except (KeyError, IndexError, TypeError, ValueError, ZeroDivisionError):        # 數據少了一項，圖表照常
            st.html('<h2>AI 數據洞察</h2><p class="soft">目前的數據不足以整理成洞察，請參考上方的圖表。</p>')
            return
        st.html('<h2>AI 數據洞察</h2><p class="soft">由 Gemini 協助解讀這一頁算好的數據。它是閱讀輔助，不是研究結論，請以圖表和數據為準。</p>' + (f'<p class="fixed">{FIXED[page]}</p>' if page in FIXED else ""))
        spot, kept = st.empty(), reader.last(page)
        if kept:
            with spot.container():
                told(kept["out"], kept["facts"])
                day, old = frame.day(kept["at"]), kept["facts"] != given
                st.html(f'<p class="note">{day}由 Gemini 產生。{"之後數據已更新，這裡列的是當時的數據。" if old else ""}{f"另有 {kept["dropped"]} 句沒有通過數據檢查，已略過。" if kept["dropped"] else ""}系統會核對數字、單位和用語，但仍可能誤解，請對照依據的數據。</p>')
        with st.container(key="insight_acts"):
            if st.button("依最新數據重新解讀" if kept and kept["facts"] != given else "換一個切入點" if kept else "產生 AI 洞察", key="insight_make"):
                with spot, st.spinner("Gemini 正在解讀數據，約需 5～40 秒"):
                    problem = reader.ask(page, given)
                if not problem:
                    st.rerun()
                if kept:
                    with spot.container():
                        told(kept["out"], kept["facts"])
                st.warning(f"{problem}上方的圖表和分析不受影響。")
        st.html(f'<details><summary>查看傳送給 Gemini 的內容</summary><p class="note">只傳送下列彙整統計，不含代號、個人紀錄、影像或真人研究結果。</p><pre>{ui.e(reader.build_input(page, given))}</pre></details>')


# ---------- 服務改善建議 ----------

def strategy_page():
    source = SOURCES[st.session_state["bo_source"]]
    head()
    if source == REAL:
        quiet("真人研究的統計不會傳送給 Gemini，因此這裡沒有真人資料的建議。請切換到「模擬使用者」。")
        return
    data = records(source, str(paths.MARKETING_DB), paths.MARKETING_DB.stat().st_mtime if paths.MARKETING_DB.exists() else 0)
    kept = report(source, data["customer_clusters"])
    if not kept:
        quiet("還沒有分群結果，請先執行 uv run python -m rentwise.segments。")
        return
    names, groups = insights.short_names(kept["各群"]), {g["cluster"]: g for g in kept["各群"]}
    if st.session_state.get("bo_group_pick") not in groups:
        st.session_state["bo_group_pick"] = min(groups)
    chosen = st.pills("選擇族群", list(groups), format_func=lambda n: worded(names[n]), key="bo_group_pick", required=True, label_visibility="collapsed")
    name, group, total = worded(names[chosen]), groups[chosen], kept["人數"]
    left, right = st.columns([1, 1.7], gap="large")
    with left:
        title(name)
        st.html('<dl class="facts3">' + "".join(f"<div><dt>{k}</dt><dd>{ui.e(v)}</dd></div>" for k, v in strategy.facts(group, total).items()) + f'</dl><details><summary>查看傳送給 Gemini 的內容</summary><pre>{ui.e(strategy.build_input(name, group, total))}</pre></details>'
                '<p class="note">只傳送模擬資料的族群統計，不含代號、個人紀錄或表情。</p>')
    with right, st.container(key="idea"):
        turn, idea, message = strategy.kept(name, group, total)
        spot = st.empty()

        def make(label):
            """按了就問下一份，問到才換掉畫面。"""
            if not st.button(label, key="idea_make"):
                return
            with spot, st.spinner("Gemini 正在產生建議，約需 5～20 秒"):
                new, problem = strategy.ask(name, group, total, turn + 1)
            if new is None:
                st.warning(problem)
            else:
                st.rerun()
        if idea is None:
            st.html("<h2>尚未產生這一群的建議</h2><p>點選後，會把這群模擬使用者的統計數字傳送給 Gemini。</p>")
            make("產生建議")
            return
        points = lambda items: "<ul>" + "".join(f"<li>{ui.e(x)}</li>" for x in items) + "</ul>" if items else '<p class="note">這部分沒有通過數據檢查，因此不顯示。</p>'
        st.html(f"<h2>從數據看到的特徵</h2>{points(idea['wants'])}<h2>可以測試的做法</h2>{points(idea['actions'])}<h2>需要留意</h2>{points(idea['cautions'])}")
        if turn < strategy.MOST:
            make("換一份建議")
        st.html(f'<p class="note">由 Gemini 依模擬資料的統計產生，第 {turn} 份。這些是待驗證的建議，目前沒有改動網站。{ui.e(message)}</p>')


def show(run, here, links):
    """每一頁都先放選單和樣式。here 是這一頁的網址，links 是 (找房的頁面, {選單的段落: [頁面]})。"""
    st.set_page_config(f"{TITLES[here][0]}｜RentWise Insights", page_icon=str(ui.ICON_FILE), layout="wide")
    css = "".join((paths.ROOT / "assets" / name).read_text(encoding="utf-8") for name in ("emotion.css", "backstage.css", "insights/insights.css"))
    st.html(ui.styles() + f"<style>{css}</style>")
    st.logo(str(ui.LOGO_FILE), size="large")
    home, groups = links
    with st.sidebar:
        st.html('<p class="center"><b>RentWise Insights</b><span>租屋數據研究中心</span></p>')
        for name, pages in groups.items():
            if name:
                st.html(f'<p class="part">{name}</p>')
            for page in pages:
                with st.container(key="here" if page.url_path == here else f"to_{page.url_path}"):
                    st.page_link(page)
        with st.container(key="home"):
            st.page_link(home, label="回到租得懂")
    st.session_state["bo_page"] = here
    st.session_state.setdefault("bo_source", "模擬")
    for name in KEPT:           # 換到沒有這個選項的頁面時，Streamlit 會把它清掉，重新指定一次就會留著
        if name in st.session_state:
            st.session_state[name] = st.session_state[name]
    if not paths.APP_DB.exists():
        st.error("目前尚無房源資料。請先執行 `uv run python -m rentwise.update`，再重新整理頁面。")
        return
    run()


BOTH = "both"               # 可以切換模擬和真人的頁面
# 網址 → (選單上的名字, 這頁要回答的問題, 資料來源)
TITLES = {"overview": ("行為總覽", "使用者平常如何找房子？", BOTH), "groups": ("租客分群", "不同租屋族群重視哪些條件？找房困難是否不同？", BOTH), "value": ("活躍度分析", "使用者目前有多活躍？還在找房嗎？", BOTH), "conditions": ("市場條件分析", "哪些租屋條件最難被滿足？", frame.HOMES),
          "trial": ("推薦成效研究", "個人化推薦更符合需求嗎？表情資訊有額外幫助嗎？", REAL), "behaviour": ("瀏覽與收藏", "哪些房源比較常被收藏？", BOTH), "strategy": ("服務改善建議", "各族群的找房體驗可以怎麼改善？", BOTH), "emotion": ("表情模型示範", "表情模型如何判讀畫面？", None),
          "mood": ("舊版看房研究", "看到開價和預估租金後，評分如何改變？", REAL)}
MENU = {"": [(overview, "overview"), (groups_page, "groups"), (value_page, "value"), (conditions_page, "conditions"), (trial_page, "trial")],
        "附錄": [(behaviour, "behaviour"), (strategy_page, "strategy"), (emotion_page, "emotion"), (mood_homes_page, "mood")]}


def pages(home):
    """給 app.py 註冊的頁面。home 是找房的頁面。"""
    groups = {}
    links = home, groups
    for part, items in MENU.items():
        groups[part] = [st.Page(partial(show, run, path, links), title=TITLES[path][0], url_path=path) for run, path in items]
    return [page for part in groups.values() for page in part]
