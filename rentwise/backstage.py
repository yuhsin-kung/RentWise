"""行銷分析後台（大數據課期末）。從找房網站右上角的「行銷後台」進來，公開版沒有。"""

import json
from functools import partial

import pandas as pd
import streamlit as st

from rentwise import camera, emotion, findings, insights, marketing, paths, segments, strategy, ui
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
ADVICE = {"低預算小坪數": "先推平價雅房和分租套房", "高預算大坪數": "先推坪數大的整層住家", "重視電梯陽台": "先推電梯、陽台齊全的房源", "不挑電梯陽台": "先推沒電梯但租金低的房源", "找可養寵物": "開可養寵物專區", "不養寵物": "不用強調寵物條件",
          "離捷運遠也看": "先推離捷運遠但租金低的房源", "要離捷運近": "先推離捷運近的房源", "看得仔細": "把費用和條件寫完整", "看得快": "重點放在照片和租金", "常收藏比較": "提醒用比較功能", "少收藏比較": "先推少量、最符合條件的房源"}
ACTIONS = {"高價值活躍顧客": "優先看到新上架的好房源", "忠誠顧客": "提供比較和費用試算", "潛力顧客": "推薦相近房源，增加收藏", "新進顧客": "帶他設定偏好、認識租補", "流失風險顧客": "告訴他收藏的房源降價了", "沉睡顧客": "先問是否已經租到，再決定要不要聯絡"}
ANY_AREA, ANY_RENT = "全部地區", "全部租金"
BAND_COLORS = {"比行情高": "#a63d17", "和行情差不多": MAIN, "比行情低": "#1f6b45"}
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


def looks(groups):
    """{群的編號: (短名稱, 顏色)}"""
    return {n: (name, COLORS[i] if i < len(COLORS) else OTHER) for i, (n, name) in enumerate(insights.short_names(groups).items())}


# ---------- 畫面零件 ----------

def head(title, switch=True):
    """標題和模擬、真人的切換。"""
    left, right = st.container(key="head").columns([4, 1], vertical_alignment="center")
    left.html(f"<h1>{ui.e(title)}</h1>")
    if switch:
        right.segmented_control("資料來源", list(SOURCES), key="bo_source", required=True, label_visibility="collapsed")


def honest(source):
    st.html('<p class="sim">模擬資料：房源是真的，人和操作是電腦產生的，只用來展示分析流程。</p>' if source == SIMULATED else '<p class="sim">真人資料：同意記錄的體驗者。人數少，只能當作初步觀察。</p>')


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
        head("還沒有真人資料")
        quiet("等體驗者同意並開始使用後，這裡會自動出現結果。現在可以先切到「模擬」。")
    else:
        head("還沒有模擬資料")
        quiet("請先執行 uv run python -m rentwise.simulate，再執行 uv run python -m rentwise.segments。")
    return None


def places():
    return homes(paths.APP_DB, paths.APP_DB.stat().st_mtime)


def group_names(source, data):
    kept = report(source, data["customer_clusters"])
    return looks(kept["各群"]) if kept else {}


# ---------- 八頁 ----------

def kpis(now, before):
    def one(name, value, unit, change, by="%"):
        if value is None:
            return f'<div><dt>{name}</dt><dd><b>–</b></dd></div>'
        said = "" if change is None else "和前 30 天一樣" if round(change) == 0 else f'{"↑" if change > 0 else "↓"} 比前 30 天{"多" if change > 0 else "少"} {abs(change):.0f}{by}'
        return f'<div><dt>{name}</dt><dd><b>{value:,.0f}</b>{unit}</dd><p>{said}</p></div>'
    grow = lambda k: (now[k] / before[k] - 1) * 100 if before and before[k] else None
    rate = now["rate"] - before["rate"] if before and None not in (now["rate"], before["rate"]) else None
    st.html('<dl class="kpis">' + one("使用人數", now["people"], " 人", grow("people")) + one("看過的房源", now["views"], " 次", grow("views")) + one("收藏", now["saves"], " 次", grow("saves"))
            + one("收藏轉換率", now["rate"], "%", rate, " 個百分點") + "</dl>")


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
        return f"<td>{count} 間</td>" if count >= full else f'<td class="no">{f"{count}／{full} 間" if count else "還沒做"}</td>'
    rows = ""
    for code, x in people.iterrows():
        rated = f'<td>{x["rated"]} 間{"" if x["three"] else "，只比前兩種"}</td>' if x["done"] else cell(x["rated"], int(x["of"]) if x["rated"] and x["of"] else 9)
        rows += f'<tr><td><b>{ui.e(code)}</b></td>{cell(x["homes"], segments.FEWEST_HOMES)}<td{"" if x["explored"] else ' class="no"'}>{"玩完" if x["explored"] else "還沒做"}</td>{cell(x["toured"], findings.TOURED)}<td>{"有" if x["camera"] else "沒開"}</td>{rated}</tr>'
    title("每個人做到哪裡", "目標 5 到 15 位。沒開攝影機的人，只比前兩種推薦。")
    st.html(f'<div class="wrap"><table class="grid"><tr><th>代號</th><th>自己找房</th><th>你有多懂租</th><th>看房模式</th><th>攝影機</th><th>推薦評分</th></tr>{rows}</table></div>')


def overview():
    people = None
    if SOURCES[st.session_state["bo_source"]] == REAL and not (data := everyone())["users"].empty:
        people = findings.progress(data)
        head(f"{len(people)} 位體驗者，{people['done'].sum()} 位完成三步")
        honest(REAL)
        progress_table(people)
        if data["events"].empty:
            quiet("還沒有人開始找房。")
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
        said = f"{period}有 {total['people']:,} 人使用" + (f"，{total['rate']:.0f}% 收藏過房源" if total["rate"] is not None else "")
        if people is None:
            head(said)
        else:
            title(said)
    if people is None:
        honest(source)
    if now.empty:
        quiet("這些條件下沒有使用紀錄，換個條件試試。")
        return
    kpis(total, insights.totals(before) if before is not None else None)
    users = now["user_id"].unique()
    left, right = st.columns([1.75, 1], gap="large")
    with left:
        title("每天有多少人使用", f"{start:%Y/%m/%d} 到 {end:%Y/%m/%d}")
        chart(trend_chart(insights.daily(now, start, end)), "trend")
    with right:
        clusters = data["customer_clusters"]
        count = clusters.loc[clusters["user_id"].isin(users), "cluster"].value_counts().sort_index()
        missing = len(users) - count.sum()
        title("這些人是哪一群", f"另有 {missing:,} 人看過的房源太少，沒有分群" if missing and names else "")
        if names and len(count):
            chart(ring_chart(count, names), "ring")
            st.html('<ul class="ring">' + "".join(f'<li><i style="background:{names[i][1]}"></i>{ui.e(names[i][0])}<b>{v / count.sum() * 100:.0f}%</b></li>' for i, v in count.items()) + "</ul>")
        else:
            quiet("還沒有分群結果。")
    one, two, three = st.columns(3, gap="large")
    with one:
        title("最常看的行政區", "看過幾次")
        area = insights.areas(now, spot)
        if len(area):
            chart(bars(area.index, area, [f"{v:,}" for v in area], [True] * len(area), "看過幾次："), "areas")
        else:
            quiet("沒有看過房源。")
    with two:
        told = data["users"].loc[data["users"]["user_id"].isin(users), "budget"].dropna()
        title("租金預算", "幾人" + (f"，另有 {len(users) - len(told):,} 人沒填" if len(told) < len(users) else ""))
        count = insights.in_bands(told, insights.BUDGETS)
        chart(bars(count.index, count, [f"{v:,}" for v in count], [True] * len(count), "人數："), "budget")
    with three:
        title("從看房到前往 591", "百分比是占看過房源的人")
        steps = insights.funnel(now)
        most = max(1, next(iter(steps.values())))
        st.html('<ol class="funnel">' + "".join(f'<li><span>{n}</span><b>{v:,} 人</b><em>{v / most * 100:.0f}%</em><i style="width:{v / most * 100:.1f}%"></i></li>' for n, v in steps.items()) + "</ol>")


def equipment_chart(rates, say="{:.1f}", unit="%"):
    """有和沒有各一個點，數字寫在外側。"""
    fig = _figure(24 + 52 * len(rates), l=4, r=20, t=8, b=8)
    for name, (without, have) in rates.items():
        fig.add_scatter(x=[without, have], y=[name, name], mode="lines", line=dict(color=LIGHT, width=3), hoverinfo="skip")
    for i, (color, which) in enumerate([("#8fa9c4", "沒有或沒寫"), (MAIN, "有")]):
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
            head("消費者行為")
        else:
            seen, when = insights.pairs(now, spot), insights.hours(now)
            busiest = int(when.sum(axis=0).argmax()) * 2
            equipment = insights.by_equipment(seen)
            liked = [n for n, (without, have) in equipment.items() if have - without >= 1][:2]
            head(f"{insights.between(busiest, busiest + 2)}最多人找房" + (f"，有{'、有'.join(liked)}的更常被收藏" if liked else ""))
    honest(source)
    if now.empty:
        quiet("這些條件下沒有使用紀錄，換個條件試試。")
        return
    few = f"看過不到 {insights.FEWEST} 間，還算不出可靠的比例。"
    left, right = st.columns(2, gap="large")
    with left:
        title("哪個租金區間最常被收藏", "看過的房源裡，有多少被收藏")
        rates = insights.by_rent(seen)
        if rates:
            chart(bars(rates, rates.values(), [f"{v:.1f}%" for v in rates.values()], [v == max(rates.values()) for v in rates.values()], "收藏率"), "rents")
        else:
            quiet(few)
    with right:
        title("有這項設備，收藏率差多少", "收藏率（%）")
        if equipment:
            key([("沒有或沒寫", "#8fa9c4"), ("有", MAIN)])
            chart(equipment_chart(equipment), "equipment")
        else:
            quiet(few)
    left, right = st.columns([1.75, 1], gap="large")
    with left:
        title("大家什麼時候找房", "顏色越深，造訪越多")
        hours = [f"{2 * i}–{2 * i + 2}" for i in range(12)]
        fig = heat(when, hours, insights.WEEK, when, 300, tip="%{y} %{x} 點：%{z} 次造訪<extra></extra>", write=False)
        fig.update_xaxes(tickvals=hours[::2])
        chart(fig, "when")
    with right:
        title("看過 AI 避雷的房源更常被收藏嗎", "收藏率。本來就喜歡的房源也比較會去查，所以這不代表是避雷造成的。")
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
    (left, right), (down, up) = [insights.ends({k: v[i] for k, v in weights.items()}) for i in (0, 1)]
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


def groups_page():
    got = opened()
    if not got:
        return
    source, data = got
    kept = report(source, data["customer_clusters"])
    if not kept:
        head("還沒有分群結果")
        honest(source)
        quiet("請先執行 uv run python -m rentwise.segments。" if source == SIMULATED else f"看過至少 {segments.FEWEST_HOMES} 間房源的真人要滿 {segments.FEWEST_PEOPLE} 位，才分得出穩定的群。")
        return
    groups, names = kept["各群"], looks(kept["各群"])
    head(f"{kept['人數']:,} 人依看房行為分成 {kept['群數']} 群")
    honest(source)
    st.html('<div class="groups">' + "".join(
        f'<div><h3><i style="background:{names[g["cluster"]][1]}"></i>{ui.e(names[g["cluster"]][0])}</h3><p class="big"><b>{g["人數"]:,}</b> 人<span>{g["人數"] / kept["人數"] * 100:.0f}%</span></p><p>預算平均 {g["平均"]["租金預算"]:,.0f} 元</p>'
        f'<p>{ui.e(ADVICE[g["name"].split("、")[0]])}</p></div>' for g in groups) + "</div>")
    left, right = st.columns([1.75, 1], gap="large")
    with left:
        title("每個點是一個人，靠近的人行為相似")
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
    title("各群和平均差多少", "藍色比平均高，橘色比平均低，單位是標準差")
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
        head("還沒有顧客價值分數")
        honest(source)
        quiet("請先執行 uv run python -m rentwise.segments" + (" --source real。" if source == REAL else "。"))
        return
    count = scores["segment"].value_counts().reindex(segments.SEGMENTS, fill_value=0)
    head(f"{count['沉睡顧客'] / len(scores) * 100:.0f}% 的人 30 天以上沒來，{count['高價值活躍顧客']:,} 人是高價值活躍顧客")
    honest(source)
    title("六類顧客", f"算到 {scores['as_of'].iloc[0].replace('-', '/')}。依多久沒來、近 30 天來幾天和租金預算分類；沒有成交紀錄，所以用預算代替消費金額。")
    table(["顧客類型", "人數", "可以怎麼做"], [(n, f"{v:,}", v / count.max() * 100, ACTIONS[n]) for n, v in count.items()])
    left, right = st.columns(2, gap="large")
    with left:
        title("多久沒來 × 多常來", "左邊是最後一次造訪，上面是近 30 天來幾天")
        z = insights.recency_table(scores)
        with st.container(key="wide_recency"):
            chart(heat(z, ["0 天", "1–2 天", "3–4 天", "5–7 天", "8 天以上"], ["0–2 天前", "3–6 天前", "7–13 天前", "14–29 天前", "30 天以上"], [[f"{v:,}" if v else "" for v in row] for row in z], 300, high=max(1, pd.Series(z.ravel()).nlargest(2).iloc[-1] * 1.2),
                       tip="%{y}來過，近 30 天來 %{x}：%{z} 人<extra></extra>"), "recency")
    with right:
        title("哪一群最活躍", "每一群裡，六類顧客各占多少")
        names = group_names(source, data)
        if not names:
            quiet("還沒有分群結果。")
            return
        both = insights.crossing(data["customer_clusters"], scores, names)
        with st.container(key="wide_cross"):
            chart(heat(both.to_numpy(), [s.removesuffix("顧客").removesuffix("活躍") for s in both.columns], list(both.index), [[f"{v:.0f}%" for v in row] for row in both.to_numpy()], 300), "cross")


def emotion_page():
    head("看房時，表情和平常差多少", switch=False)
    if not emotion.ready():
        quiet("還沒有表情模型，請先執行 uv run python -m rentwise.emotion。")
        return
    if not camera.agreed("我同意，開始體驗"):
        return
    left, right = st.columns([1.75, 1], gap="large")
    with right:
        watch, playing = camera.camera()
        st.html('<p class="note">畫面只在這台電腦計算，不存照片。這一頁只是示範，結果不會存；要留下紀錄，請從房源頁進看房模式。</p>')
    with left:
        camera.trial(watch, playing)


def few_people(name, what, need):
    """資料還不夠的頁面：說明缺什麼、之後會看到什麼。"""
    head(name, switch=False)
    st.html(f'<div class="empty"><h2>還沒有足夠的資料</h2><p>{ui.e(need)}</p><h3>之後會看到</h3><ul>' + "".join(f"<li>{ui.e(x)}</li>" for x in what) + "</ul></div>")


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
        fig.add_scatter(x=["照片", "租金", "行情"], y=values, mode="lines+markers", line=dict(color=BAND_COLORS[name], width=2.5), marker=dict(size=9), cliponaxis=False, hovertemplate=name + "，看%{x}後：%{y:.1f} 分<extra></extra>")
        fig.add_annotation(x=1, xref="paper", y=values[-1], text=f"{name.replace('和行情', '')} {values[-1]:.1f}", showarrow=False, xanchor="left", xshift=10, yshift=place[name] - over - (values[-1] - 1) * height, font=dict(size=14, color=INK))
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
        few_people("表情與房源", ["知道租金和行情後，評分怎麼變", "採光、裝潢、陽台和電梯，哪一種讓人比較開心", "表情和自己給的評分一不一致"], f"每種價位至少要有 {findings.FEWEST} 次評分，現在共 {len(seen)} 次。表情不用模擬資料代替。")
        return
    most, people = findings.biggest_change(lines), seen["user_id"].nunique()
    head(f"{'租金' + most[0]}的房子，知道行情後評分{'掉' if most[1] < 0 else '升'}最多" if most else "知道價格後，評分沒什麼變", switch=False)
    st.html(f'<p class="sim">真人資料：{people} 位體驗者、{len(seen)} 次看房。人數少，只能當作初步觀察。每個人都是先看照片再看價格，變化也可能是看久了造成的。</p>')
    felt = findings.with_moods(seen, data["emotion_logs"])
    few = f"有表情的次數還不夠，現在 {len(felt)} 次。"
    left, right = st.columns(2, gap="large")
    with left:
        title("知道價格後，評分怎麼變", "平均評分，滿分 5 分")
        chart(slope_chart(lines), "reveal")
    with right:
        title("哪種房間讓人比平常開心", "只看照片時，比自己平常多幾個百分點的開心")
        if looks := findings.by_look(felt):
            key([("沒有或沒寫", "#8fa9c4"), ("有", MAIN)])
            chart(equipment_chart({k: tuple(round(x) + 0 for x in v) for k, v in looks.items()}, "{:+.0f}", " 個百分點"), "looks")
            st.html('<p class="note">採光和新裝潢看刊登有沒有寫，不是我們判斷的。</p>')
        else:
            quiet(few)
    left, right = st.columns(2, gap="large")
    with left:
        if len(felt) >= findings.FEWEST:
            table, same, total = findings.agreement(felt)
            title(f"表情和自己給的評分，{total} 次裡有 {same} 次一致", "數字是次數。表情只當參考，評分才是答案。")
            split_bars(table)
        else:
            title("表情和自己給的評分一致嗎")
            quiet(few)
    with right:
        title("看照片時比較開心，之後比較想收藏嗎", "最後勾「想收藏」的比例。只能說一起出現，不能說是表情造成的。")
        if saves := findings.save_by_mood(felt):
            chart(bars(saves, saves.values(), [f"{v:.0f}%" for v in saves.values()], [True] * len(saves), "想收藏"), "saves")
        else:
            quiet(few)


# ---------- 推薦實驗 ----------

def lanes(tests, scores):
    """每種方式一列：每個人一個點，深色直線是平均。"""
    at, saves = lambda v: (v - 1) / 4 * 100, findings.arm_saves(tests)
    out = '<div class="lane top2"><span>推薦方式</span><div class="scale"><span>1 分</span><span>3 分</span><span>5 分</span></div><span>平均評分</span><span>想收藏</span></div>'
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
        few_people("推薦實驗", ["只看條件、加上偏好和行為、再加上表情，哪一種評分比較高", "推薦的房源裡，有多少想收藏", "是不是先看到的比較吃香"], "要等體驗者評完推薦的房源。每個人都評同樣幾種方式，順序打散，也不會先說是哪一種。")
        return
    scores = findings.arm_scores(tests)[arms]
    mean, people = scores.mean(), len(scores)
    gain = mean["B"] - mean["A"]
    if people < findings.FEWEST:
        head(f"才 {people} 位評完，還不能下結論", switch=False)
    else:
        head("加上偏好和行為，和只看條件差不多" if abs(gain) < findings.CLOSE else f"加上偏好和行為後，評分比只看條件{compare_words(gain)}", switch=False)
    others = two["user_id"].nunique() - people
    st.html(f'<p class="sim">真人資料：{people} 位{"三種都" if len(arms) == 3 else "前兩種都"}評完。人數少，只能當作初步觀察。{f"另有 {others} 位沒有第三種，不算在內。" if others else ""}</p>')
    if len(arms) == 3 and people >= findings.FEWEST:
        gap, alike = mean["C"] - mean["B"], findings.shared(tests)
        said = f"和不加表情的 {mean['B']:.1f} 分差不多" if abs(gap) < findings.CLOSE else f"比不加表情的 {mean['B']:.1f} 分{compare_words(gap)}"
        st.html(f'<p>再加上表情，平均 {mean["C"]:.1f} 分，{said}{"，所以還不能說表情有幫助" if gap < findings.CLOSE else ""}。這兩種各選 {findings.PICKS} 間，{f"平均有 {alike:.1f} 間一樣" if alike else "沒有重複"}。</p>')
    lanes(tests, scores)
    st.html('<p class="note">一個淡色點是一個人，深色直線是平均。</p>')
    left, right = st.columns(2, gap="large")
    with left:
        title("每個人最喜歡哪一種", "同分時都算")
        top = findings.favourites(scores)
        chart(bars([NAMES[k][0] for k in arms], [top[k] for k in arms], [f"{top[k]} 人" for k in arms], [True] * len(arms), "最喜歡的有"), "top")
    with right:
        title("觀看順序與推薦評分的關係", "依看到的順序算平均評分。差很多的話，結果就不能直接相信。")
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
    head("選一群人，讓 AI 依數字給建議")
    if not kept:
        quiet(f"真人至少要 {segments.FEWEST_PEOPLE} 位才分得出穩定的群，所以沒有各群的建議。請切到「模擬」。" if source == REAL else "還沒有分群結果，請先執行 uv run python -m rentwise.segments。")
        return
    honest(source)
    names, groups = insights.short_names(kept["各群"]), {g["cluster"]: g for g in kept["各群"]}
    if st.session_state.get("bo_group_pick") not in groups:
        st.session_state["bo_group_pick"] = min(groups)
    chosen = st.pills("選一群人", list(groups), format_func=names.get, key="bo_group_pick", required=True, label_visibility="collapsed")
    name, group, total = names[chosen], groups[chosen], kept["人數"]
    left, right = st.columns([1, 1.7], gap="large")
    with left:
        title(name)
        st.html('<dl class="facts3">' + "".join(f"<div><dt>{k}</dt><dd>{ui.e(v)}</dd></div>" for k, v in strategy.facts(group, total).items()) + f'</dl><details><summary>看送給 Gemini 的內容</summary><pre>{ui.e(strategy.build_input(name, group, total))}</pre></details>'
                '<p class="note">只送這些統計數字，沒有代號、個人紀錄或表情。</p>')
    with right, st.container(key="idea"):
        turn, idea, message = strategy.kept(name, group, total)
        spot = st.empty()

        def make(label):
            """按了就問下一份，問到才換掉畫面。"""
            if not st.button(label, key="idea_make"):
                return
            with spot, st.spinner("Gemini 正在寫，約需 5～20 秒"):
                new, problem = strategy.ask(name, group, total, turn + 1)
            if new is None:
                st.warning(problem)
            else:
                st.rerun()
        if idea is None:
            st.html("<h2>還沒有這一群的建議</h2><p>按下後，會把這群人的統計數字送給 Google Gemini。</p>")
            make("產生建議")
            return
        points = lambda items: "<ul>" + "".join(f"<li>{ui.e(x)}</li>" for x in items) + "</ul>" if items else '<p class="note">這一份寫的和數字對不上，沒有列出。</p>'
        st.html((f"<blockquote>{ui.e(idea['copy'])}</blockquote>" if idea["copy"] else '<p class="note">這一份的文案和數字對不上，沒有列出。</p>') + f"<h2>這群人在意什麼</h2>{points(idea['wants'])}<h2>可以怎麼做</h2>{points(idea['actions'])}")
        with st.container(key="idea_acts", horizontal=True):
            if idea["copy"]:
                _copy((paths.ROOT / "assets" / "copy" / "copy.js").stat().st_mtime)(key="copy", data={"text": idea["copy"]}, width="content")
            if turn < strategy.MOST:
                make("換一份建議")
        st.html(f'<p class="note">Gemini 依這群人的統計數字寫的，第 {turn} 份。{ui.e(message)}</p>')


def show(run, here, links):
    """後台的每一頁都先放選單和樣式。here 是這一頁的網址，links 是 (找房的頁面, {選單的段落: [頁面]})。"""
    st.set_page_config("行銷分析後台", page_icon=str(ui.ICON_FILE), layout="wide")
    css = "".join((paths.ROOT / "assets" / name).read_text(encoding="utf-8") for name in ("emotion.css", "backstage.css"))
    st.html(ui.styles() + f"<style>{css}</style>")
    st.logo(str(ui.LOGO_FILE), size="large")
    home, groups = links
    with st.sidebar:
        for name, pages in groups.items():
            st.html(f'<p class="part">{name}</p>')
            for page in pages:
                with st.container(key="here" if page.url_path == here else f"to_{page.url_path}"):
                    st.page_link(page)
        with st.container(key="home"):
            st.page_link(home, label="回到找房")
    st.session_state.setdefault("bo_source", "模擬")
    for name in KEPT:           # 換到沒有這個選項的頁面時，Streamlit 會把它清掉，重新指定一次就會留著
        if name in st.session_state:
            st.session_state[name] = st.session_state[name]
    if not paths.APP_DB.exists():
        st.error("目前尚無房源資料。請先執行 `uv run python -m rentwise.update`，再重新整理頁面。")
        return
    run()


MENU = {"顧客分析": [(overview, "總覽", "overview"), (behaviour, "消費者行為", "behaviour"), (groups_page, "顧客分群", "groups"), (value_page, "顧客價值", "value")],
        "真人體驗": [(emotion_page, "表情辨識", "emotion"), (mood_homes_page, "表情與房源", "mood"), (strategy_page, "行銷策略", "strategy"), (trial_page, "推薦實驗", "trial")]}


def pages(home):
    """給 app.py 註冊的頁面。home 是找房的頁面。"""
    groups = {}
    links = home, groups
    for part, items in MENU.items():
        groups[part] = [st.Page(partial(show, run, path, links), title=name, url_path=path) for run, name, path in items]
    return [page for part in groups.values() for page in part]
