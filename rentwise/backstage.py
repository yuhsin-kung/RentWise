"""RentWise Insights 租屋數據研究中心（大數據課期末）。從找房網站右上角的「數據研究」進來，公開版沒有。

五頁主要分析加上附錄。每頁共用的研究問題、資料來源和主要發現在 frame.py。
"""

import json
from functools import partial

import pandas as pd
import streamlit as st

from rentwise import camera, conditions, emotion, findings, frame, insights, marketing, paths, segments, store, strategy, ui
from rentwise.findings import HAPPY, NAMES, SAME, UNHAPPY
from rentwise.market import CONFIG, INK, LIGHT, LINE, MAIN, SOFT, _figure
from rentwise.marketing import REAL, SIMULATED
from rentwise.showcase import bars

SOURCES = {"模擬": SIMULATED, "真人": REAL}
COLORS = ["#2b6cb0", "#e39a2d", "#2f9e6e", "#a8457f"]      # 檢查過色盲也分得出來；超過四群時其餘用灰色，靠名稱分
OTHER = "#8a97a5"
BLUES = [[0, "#f3f7fb"], [.5, "#8fb0d1"], [1, MAIN]]
AROUND = [[0, "#c8742a"], [.5, "#f2f3f5"], [1, "#2b6cb0"]]
SHORT = {"rent": None, "budget": "預算", "ping": "坪數", "seconds": "看多久", "save_rate": "收藏", "compares": "比較", "walk_m": "離捷運", "elevator": "電梯", "balcony": "陽台", "pet": "寵物"}
ADVICE = {"低預算小坪數": "可先試排租金較低的雅房和分租套房", "高預算大坪數": "可先試排坪數較大的整層住家", "重視電梯陽台": "可先試排有電梯和陽台的房源", "不挑電梯陽台": "可先試排無電梯、租金較低的房源", "找可養寵物": "可提供可養寵物的快速篩選", "不養寵物": "寵物條件不必放在最前面",
          "離捷運遠也看": "可先試排離捷運較遠、租金較低的房源", "要離捷運近": "可先試排離捷運較近的房源", "看得仔細": "可完整列出費用和條件", "看得快": "可把照片和租金放在前面", "常收藏比較": "可提供房源比較的入口", "少收藏比較": "可先顯示少量、較符合條件的房源"}
ACTIONS = {"高價值活躍顧客": "優先顯示新上架的房源", "忠誠顧客": "提供比較和費用試算", "潛力顧客": "推薦條件相近的房源", "新進顧客": "協助設定偏好、認識租補", "流失風險顧客": "提供收藏房源的降價資訊", "沉睡顧客": "可能已找到房，先確認是否仍有需求"}
# 畫面上的說法。資料庫和分群報告裡的名稱不變，存過的分群結果才對得起來
KIND_SAID = {"高價值活躍顧客": "近期活躍、預算 2 萬以上", "忠誠顧客": "近期活躍、預算未滿 2 萬", "潛力顧客": "近期來過、造訪較少", "新進顧客": "近 14 天首次造訪", "流失風險顧客": "14～29 天未造訪", "沉睡顧客": "30 天以上未造訪"}
KIND_SHORT = {"高價值活躍顧客": "高預算", "忠誠顧客": "活躍", "潛力顧客": "少造訪", "新進顧客": "新使用者", "流失風險顧客": "14–29 天", "沉睡顧客": "30 天+"}
GROUP_SAID = {"高預算大坪數": "預算和坪數較高", "低預算小坪數": "預算和坪數較低", "重視電梯陽台": "常看有電梯陽台", "不挑電梯陽台": "較少看電梯陽台", "找可養寵物": "常看可養寵物房源", "不養寵物": "較少看可養寵物房源", "離捷運遠也看": "常看離捷運較遠房源", "要離捷運近": "常看近捷運房源",
              "看得仔細": "瀏覽時間較長", "看得快": "瀏覽時間較短", "常收藏比較": "較常收藏和比較", "少收藏比較": "較少收藏和比較"}
ANY_AREA, ANY_RENT = "全部地區", "全部租金"
BAND_COLORS = {"高於預估範圍": "#a63d17", "在預估範圍內": MAIN, "低於預估範圍": "#1f6b45"}
MOOD_COLORS = {HAPPY: (MAIN, "#fff"), SAME: ("#d5dfe9", INK), UNHAPPY: ("#dda27f", INK)}
KEPT = ["bo_group_pick", "bo_source", "bo_period", "bo_area", "bo_rent", "bo_group"]       # 換頁後要記得的選擇。找房那邊也有叫 rent 的元件，所以加上 bo_ 分開


@st.cache_data(show_spinner="正在讀取房源", max_entries=1)
def homes(path, changed):
    return marketing.homes(path)[["id", "district", *insights.EQUIPMENT.values()]]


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
    head(used=used, note=f"網站共收錄 {listed:,} 則房源。本頁排除社會住宅及開價已扣除補助的 {listed - used:,} 則刊登，共納入 {used:,} 則進行市場分析。")
    frame.charts("conditions", data)


# ---------- 使用者行為、分群、活躍度 ----------

def kpis(now, before):
    def one(name, value, unit, change, by="%"):
        if value is None:
            return f'<div><dt>{name}</dt><dd><b>–</b></dd></div>'
        said = "" if change is None else "和前 30 天一樣" if round(change) == 0 else f'{"↑" if change > 0 else "↓"} 比前 30 天{"多" if change > 0 else "少"} {abs(change):.0f}{by}'
        return f'<div><dt>{name}</dt><dd><b>{value:,.0f}</b>{unit}</dd><p>{said}</p></div>'
    grow = lambda k: (now[k] / before[k] - 1) * 100 if before and before[k] else None
    rate = now["rate"] - before["rate"] if before and None not in (now["rate"], before["rate"]) else None
    st.html('<dl class="kpis">' + one("不同使用者", now["people"], " 人", grow("people")) + one("開啟房源詳細頁", now["views"], " 次", grow("views")) + one("收藏", now["saves"], " 次", grow("saves"))
            + one("看過房源者的收藏比例", now["rate"], "%", rate, " 個百分點") + "</dl>")


def trend_chart(days):
    fig = _figure(330, l=4, r=16, t=12, b=4)
    fig.add_scatter(x=days.index, y=days, mode="lines", line=dict(color=MAIN, width=2.5), fill="tozeroy", fillcolor="rgba(43,79,124,.08)", hovertemplate="%{x|%m/%d}：%{y} 人<extra></extra>")
    fig.update_xaxes(tickformat="%m/%d", nticks=6)
    fig.update_yaxes(showgrid=True, gridcolor=LINE, nticks=4, rangemode="tozero")
    fig.update_layout(hovermode="x")
    return fig


def ring_chart(count, names):
    fig = _figure(210, l=0, r=0, t=0, b=0)
    fig.add_pie(labels=[names[i][0] for i in count.index], values=count, hole=.66, sort=False, marker=dict(colors=[names[i][1] for i in count.index], line=dict(color="#fff", width=3)), textinfo="none", hovertemplate="%{label}：%{value} 人，%{percent}<extra></extra>")
    fig.add_annotation(text=f"<b style='font-size:24px'>{count.sum():,}</b><br>人", showarrow=False, font=dict(size=14))
    return fig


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


def overview():
    people = None
    if SOURCES[st.session_state["bo_source"]] == REAL and not (data := everyone())["users"].empty:
        people = findings.progress(data)
        head(f"{len(people)} 位體驗者，{people['done'].sum()} 位完成三個步驟")
        progress_table(people)
        if data["events"].empty:
            quiet("目前還沒有找房紀錄。")
            return
    got = opened()
    if not got:
        return
    source, data = got
    spot, names = places(), group_names(source, data)
    top = st.container(key="top")
    now, before, start, end = filters(data, spot, names)
    total = insights.totals(now)
    period = "近 30 天" if st.session_state["bo_period"] == insights.RECENT else "全部期間"
    with top:
        said = f"{period}有 {total['people']:,} 位使用者" + (f"，看過房源的人有 {total['rate']:.0f}% 曾收藏" if total["rate"] is not None else "")
        if people is None:
            head(said)
        else:
            title(said)
    if now.empty:
        quiet("這些條件下沒有使用紀錄，換個條件試試。")
        return
    kpis(total, insights.totals(before) if before is not None else None)
    users = now["user_id"].unique()
    left, right = st.columns([1.75, 1], gap="large")
    with left:
        title("每天有多少位使用者", f"{start:%Y/%m/%d} 到 {end:%Y/%m/%d}，同一人當天只算一次")
        chart(trend_chart(insights.daily(now, start, end)), "trend")
    with right:
        clusters = data["customer_clusters"]
        count = clusters.loc[clusters["user_id"].isin(users), "cluster"].value_counts().sort_index()
        missing = len(users) - count.sum()
        title("使用者的行為分群", f"另有 {missing:,} 人的瀏覽紀錄不足，未納入分群" if missing and names else "")
        if names and len(count):
            chart(ring_chart(count, names), "ring")
            st.html('<ul class="ring">' + "".join(f'<li><i style="background:{names[i][1]}"></i>{ui.e(names[i][0])}<b>{v / count.sum() * 100:.0f}%</b></li>' for i, v in count.items()) + "</ul>")
        else:
            quiet("還沒有分群結果。")
    one, two, three = st.columns(3, gap="large")
    with one:
        title("最常瀏覽的行政區", "開啟詳細頁的次數")
        area = insights.areas(now, spot)
        if len(area):
            chart(bars(area.index, area, [f"{v:,}" for v in area], [True] * len(area), "瀏覽次數："), "areas")
        else:
            quiet("目前沒有瀏覽紀錄。")
    with two:
        told = data["users"].loc[data["users"]["user_id"].isin(users), "budget"].dropna()
        title("月租預算", "人數" + (f"，另有 {len(users) - len(told):,} 人未填" if len(told) < len(users) else ""))
        count = insights.in_bands(told, insights.BUDGETS)
        chart(bars(count.index, count, [f"{v:,}" for v in count], [True] * len(count), "人數："), "budget")
    with three:
        title("各項操作人數", "百分比以看過房源的人計算。後一項只計入也做過前幾項的人，不代表操作的先後順序。")
        steps = insights.funnel(now)
        most = max(1, next(iter(steps.values())))
        st.html('<ol class="funnel">' + "".join(f'<li><span>{n}</span><b>{v:,} 人</b><em>{v / most * 100:.0f}%</em><i style="width:{v / most * 100:.1f}%"></i></li>' for n, v in steps.items()) + "</ol>")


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


def scatter_chart(clusters, names, weights):
    fig = _figure(420, l=8, r=8, t=8, b=8)
    shown = clusters.sample(min(len(clusters), 1000), random_state=1)      # 點太密看不清楚
    for n, (name, color) in names.items():
        part = shown[shown["cluster"] == n]
        fig.add_scatter(x=part["pc1"], y=part["pc2"], mode="markers", marker=dict(size=7, color=color, opacity=.6), hovertemplate=name + "<extra></extra>")
    (left, right), (down, up) = [map(worded, insights.ends({k: v[i] for k, v in weights.items()})) for i in (0, 1)]
    fig.update_xaxes(showticklabels=False, title_text=f"← {left}　　{right} →")
    fig.update_yaxes(showticklabels=False, title_text=f"← {down}　　{up} →")
    return fig


def tried_chart(tried, column, chosen):
    fig = _figure(180, l=4, r=16, t=26, b=4)
    mark = [k == chosen for k in tried["k"]]
    fig.add_scatter(x=tried["k"], y=tried[column], mode="lines+markers", line=dict(color="#8fa9c4", width=2), marker=dict(size=[13 if m else 8 for m in mark], color=[MAIN if m else "#8fa9c4" for m in mark], opacity=1), hovertemplate="%{x} 群：%{y}<extra></extra>")
    fig.add_annotation(x=chosen, y=tried.loc[tried["k"] == chosen, column].iloc[0], text=f"<b>{chosen} 群</b>", showarrow=False, yshift=20, xshift=12)
    fig.update_xaxes(dtick=1)
    fig.update_yaxes(showgrid=True, gridcolor=LINE, nticks=4, tickformat=",")
    return fig


def enough_people(data):
    """看過夠多不同房源的有幾人。"""
    seen = data["events"][data["events"]["action"] == "click"].groupby("user_id")["listing_id"].nunique()
    return int((seen >= segments.FEWEST_HOMES).sum())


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
    groups, names = kept["各群"], looks(kept["各群"])
    head(f"{kept['人數']:,} 位使用者，依瀏覽與收藏紀錄分成 {kept['群數']} 群")
    st.html('<div class="groups">' + "".join(
        f'<div><h3><i style="background:{names[g["cluster"]][1]}"></i>{ui.e(names[g["cluster"]][0])}</h3><p class="big"><b>{g["人數"]:,}</b> 人<span>{g["人數"] / kept["人數"] * 100:.0f}%</span></p><p>平均月租預算 {g["平均"]["租金預算"]:,.0f} 元</p>'
        f'<p>{ui.e(ADVICE[g["name"].split("、")[0]])}</p></div>' for g in groups) + "</div>")
    left, right = st.columns([1.75, 1], gap="large")
    with left:
        title("使用者行為分布", "每個點代表一位使用者。把多項行為投影成平面後，不同群可能重疊。")
        key(names.values())
        chart(scatter_chart(data["customer_clusters"], names, kept["PCA權重"]), "people")
    with right:
        tried = pd.DataFrame(kept["試過的群數"])
        near = [str(k) for k in tried["k"] if abs(k - kept["手肘法建議"]) <= 1 and k > 2]
        title(f"為什麼分 {kept['群數']} 群")
        st.html(f'<h3 class="sub">手肘法：建議 {kept["手肘法建議"]} 群</h3>')
        chart(tried_chart(tried, "組內平方和", kept["手肘法建議"]), "elbow")
        st.html(f'<h3 class="sub">輪廓係數：{"、".join(near)} 群裡，{kept["群數"]} 群最高</h3>')
        chart(tried_chart(tried, "輪廓係數", kept["群數"]), "outline")
    title("各群與整體平均的差異", "藍色高於平均，橘色低於平均，單位是標準差")
    columns = {segments.FEATURES[c]: say for c, say in SHORT.items() if say}
    z = pd.DataFrame([g["和整體差幾個標準差"] for g in groups])[list(columns)].to_numpy()
    with st.container(key="wide_profile"):
        chart(heat(z, list(columns.values()), [names[g["cluster"]][0] for g in groups], [[f"{v:+.1f}" if round(v, 1) else "0" for v in row] for row in z], 36 + 50 * len(groups), AROUND, -2.2, 2.2), "profile")


def value_page():
    got = opened()
    if not got:
        return
    source, data = got
    scores = data["rfm_scores"]
    if scores.empty:
        head("還沒有找房活躍度資料", label="目前狀態")
        quiet("請先執行 uv run python -m rentwise.segments" + (" --source real。" if source == REAL else "。"))
        return
    count = scores["segment"].value_counts().reindex(segments.SEGMENTS, fill_value=0)
    head(f"{count['沉睡顧客'] / len(scores) * 100:.0f}% 的人 30 天以上未造訪")
    title("找房活躍度與預算（改良版 RFM）", f"計算至 {scores['as_of'].iloc[0].replace('-', '/')}。R 是距最近一次造訪的天數，F 是近 30 天的造訪天數，M 是月租預算，沒有實際消費金額。未再造訪，也可能是已找到房。")
    table(["使用者類型", "人數", "可以嘗試的做法"], [(KIND_SAID[n], f"{v:,}", v / count.max() * 100, ACTIONS[n]) for n, v in count.items()])
    left, right = st.columns(2, gap="large")
    with left:
        title("最近造訪 × 造訪頻率", "左側是最近一次造訪，上方是近 30 天的造訪天數，格內是人數")
        z = insights.recency_table(scores)
        with st.container(key="wide_recency"):
            chart(heat(z, ["0 天", "1–2 天", "3–4 天", "5–7 天", "8 天以上"], ["0–2 天前", "3–6 天前", "7–13 天前", "14–29 天前", "30 天以上"], [[f"{v:,}" if v else "" for v in row] for row in z], 300, high=max(1, pd.Series(z.ravel()).nlargest(2).iloc[-1] * 1.2),
                       tip="%{y}來過，近 30 天來 %{x}：%{z} 人<extra></extra>"), "recency")
    with right:
        title("各行為分群的活躍度", "每一群裡，六種使用者類型的占比。活躍指近 30 天造訪 5 天以上；高預算指其中預算 2 萬元以上；14–29 天、30 天+ 是未造訪的天數。")
        names = group_names(source, data)
        if not names:
            quiet("還沒有分群結果。")
            return
        both = insights.crossing(data["customer_clusters"], scores, names)
        with st.container(key="wide_cross"):
            chart(heat(both.to_numpy(), [KIND_SHORT[s] for s in both.columns], list(both.index), [[f"{v:.0f}%" for v in row] for row in both.to_numpy()], 300), "cross")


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


# ---------- 推薦實驗 ----------

def lanes(tests, scores):
    """每種方式一列：每個人一個點，深色直線是平均。"""
    at, saves = lambda v: (v - 1) / 4 * 100, findings.arm_saves(tests)
    out = '<div class="lane top2"><span>推薦方式</span><div class="scale"><span>1 分</span><span>3 分</span><span>5 分</span></div><span>平均評分</span><span>願意收藏</span></div>'
    for arm in scores:
        before, dots = {}, ""
        for code, v in scores[arm].items():             # 同分的人上下錯開，不會疊成一點
            n = before[round(v, 3)] = before.get(round(v, 3), -1) + 1
            dots += f'<i style="left:{at(v):.1f}%;margin-top:{-6.5 + (n + 1) // 2 * (9 if n % 2 else -9):.1f}px" title="{ui.e(code)}：{v:.1f} 分"></i>'
        out += f'<div class="lane"><div><b>{NAMES[arm][0]}</b><p class="note">{NAMES[arm][1]}</p></div><div class="rail">{dots}<u style="left:{at(scores[arm].mean()):.1f}%"></u></div><strong>{scores[arm].mean():.1f}</strong><strong>{saves[arm]:.0f}%</strong></div>'
    st.html(f'<div class="lanes">{out}</div>')


def compare_words(gap):
    return "差不多" if abs(gap) < findings.CLOSE else f"{'高' if gap > 0 else '低'} {abs(gap):.1f} 分"


def trial_page():
    tests = findings.compared(data := everyone()["experiments"])
    two = findings.compared(data, ["A", "B"])
    arms = findings.ARMS if tests["user_id"].nunique() >= findings.FEWEST or tests["user_id"].nunique() == two["user_id"].nunique() else ["A", "B"]
    tests = tests if len(arms) == 3 else two
    if tests.empty:
        few_people(["A 條件篩選、B 條件＋偏好與行為、C B＋照片階段表情的平均評分", "各種推薦中，願意收藏的比例", "觀看順序與平均評分"], "需要體驗者完成推薦房源的評分。每個人都評同樣幾種推薦，順序隨機，評分前不會說明是哪一種。")
        return
    scores = findings.arm_scores(tests)[arms]
    mean, people = scores.mean(), len(scores)
    gain = mean["B"] - mean["A"]
    if people < findings.FEWEST:
        head(f"目前只有 {people} 位完成評分，還看不出穩定差異")
    else:
        head("加入偏好和行為後，平均評分和條件篩選相近" if abs(gain) < findings.CLOSE else f"加入偏好和行為後，平均評分比條件篩選{compare_words(gain)}")
    others = two["user_id"].nunique() - people
    st.html(f'<p class="sim">真人資料：{people} 位完成{"三種" if len(arms) == 3 else "A 和 B 兩種"}推薦的評分。人數較少，僅供初步觀察。{f"另有 {others} 位沒有 C 的評分，未列入這次比較，也不計為 0 分。" if others else ""}</p>')
    if len(arms) == 3 and people >= findings.FEWEST:
        gap, alike = mean["C"] - mean["B"], findings.shared(tests)
        said = f"和 B 的 {mean['B']:.1f} 分相近" if abs(gap) < findings.CLOSE else f"比 B 的 {mean['B']:.1f} 分{compare_words(gap)}"
        st.html(f'<p>加入表情資訊後，評分有差異嗎？C 平均 {mean["C"]:.1f} 分，{said}{"，目前看不出表情資訊帶來提升" if gap < findings.CLOSE else ""}。兩種各選 {findings.PICKS} 間，{f"平均有 {alike:.1f} 間相同" if alike else "沒有重複"}。</p>')
    lanes(tests, scores)
    st.html('<p class="note">每個淡色點代表一位體驗者，深色直線是平均。</p>')
    left, right = st.columns(2, gap="large")
    with left:
        title("各種推薦獲得最高分的人數", "同分時分別計入，所以總數可能超過體驗人數")
        top = findings.favourites(scores)
        chart(bars([NAMES[k][0] for k in arms], [top[k] for k in arms], [f"{top[k]} 人" for k in arms], [True] * len(arms), "最高分："), "top")
    with right:
        title("觀看順序與推薦評分的關係", "依觀看順序計算平均評分。如果差距較大，解讀推薦結果時需要考慮順序影響。")
        order = findings.by_position(tests)
        chart(bars(order, order.values(), [f"{v:.1f}" for v in order.values()], [True] * len(order), "平均"), "order")


# ---------- 行銷策略 ----------

@st.cache_resource(show_spinner=False)
def _copy(changed):
    return st.components.v2.component("copy", html='<button type="button" class="copy">複製文案</button>', js=(paths.ROOT / "assets" / "copy" / "copy.js").read_text(encoding="utf-8"), isolate_styles=False)


def strategy_page():
    source = SOURCES[st.session_state["bo_source"]]
    data = records(source, str(paths.MARKETING_DB), paths.MARKETING_DB.stat().st_mtime if paths.MARKETING_DB.exists() else 0)
    kept = report(source, data["customer_clusters"])
    head()
    if not kept:
        quiet(f"真人資料至少需要 {segments.FEWEST_PEOPLE} 位才會分群，目前沒有各群的建議。請切換到「模擬」。" if source == REAL else "還沒有分群結果，請先執行 uv run python -m rentwise.segments。")
        return
    names, groups = insights.short_names(kept["各群"]), {g["cluster"]: g for g in kept["各群"]}
    if st.session_state.get("bo_group_pick") not in groups:
        st.session_state["bo_group_pick"] = min(groups)
    chosen = st.pills("選一群人", list(groups), format_func=lambda n: worded(names[n]), key="bo_group_pick", required=True, label_visibility="collapsed")
    name, group, total = names[chosen], groups[chosen], kept["人數"]
    left, right = st.columns([1, 1.7], gap="large")
    with left:
        title(worded(name))
        st.html('<dl class="facts3">' + "".join(f"<div><dt>{k}</dt><dd>{ui.e(v)}</dd></div>" for k, v in strategy.facts(group, total).items()) + f'</dl><details><summary>查看送給 Gemini 的內容</summary><pre>{ui.e(strategy.build_input(name, group, total))}</pre></details>'
                f'<p class="note">只送出{"模擬資料的" if source == SIMULATED else ""}族群統計數字，不包含代號、個人紀錄或表情。</p>')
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
            st.html("<h2>尚未產生這一群的建議</h2><p>點選後，會把這群人的統計數字傳送至 Google Gemini。</p>")
            make("產生建議")
            return
        points = lambda items: "<ul>" + "".join(f"<li>{ui.e(x)}</li>" for x in items) + "</ul>" if items else '<p class="note">這份內容和統計數字不符，未顯示。</p>'
        st.html((f"<blockquote>{ui.e(idea['copy'])}</blockquote>" if idea["copy"] else '<p class="note">這份文案和統計數字不符，未顯示。</p>') + f"<h2>AI 從數字看到的偏好</h2>{points(idea['wants'])}<h2>可以嘗試的做法</h2>{points(idea['actions'])}")
        with st.container(key="idea_acts", horizontal=True):
            if idea["copy"]:
                _copy((paths.ROOT / "assets" / "copy" / "copy.js").stat().st_mtime)(key="copy", data={"text": idea["copy"]}, width="content")
            if turn < strategy.MOST:
                make("換一份建議")
        st.html(f'<p class="note">由 Gemini 依{"模擬資料的" if source == SIMULATED else ""}統計數字產生，第 {turn} 份。這些是推測，需要再用真人回饋驗證。{ui.e(message)}</p>')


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
TITLES = {"overview": ("行為總覽", "使用者平常如何找房子？", BOTH), "groups": ("租客分群", "不同租屋族群重視什麼？", BOTH), "value": ("活躍度分析", "不同活躍程度的使用者有什麼差異？", BOTH), "conditions": ("市場條件分析", "哪些租屋條件最難被滿足？", frame.HOMES),
          "trial": ("推薦成效研究", "加入行為與表情資訊，推薦會更符合喜好嗎？", REAL), "behaviour": ("瀏覽與收藏", "哪些房源比較常被收藏？", BOTH), "strategy": ("服務改善建議", "各族群的找房體驗可以怎麼改善？", BOTH), "emotion": ("表情模型示範", "表情模型如何判讀畫面？", None),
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
