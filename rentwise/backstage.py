"""行銷分析後台（大數據課期末）。從找房網站右上角的「行銷後台」進來，公開版沒有。"""

import json
from functools import partial

import pandas as pd
import streamlit as st

from rentwise import camera, emotion, insights, marketing, paths, segments, ui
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
KEPT = ["bo_source", "bo_period", "bo_area", "bo_rent", "bo_group"]       # 換頁後要記得的選擇。找房那邊也有叫 rent 的元件，所以加上 bo_ 分開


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


def budget_chart(count):
    fig = _figure(232, l=4, r=4, t=26, b=4)
    fig.add_bar(x=list(count.index), y=count, width=.6, marker=dict(color=MAIN, cornerradius=4), text=[f"{v:,}" for v in count], textposition="outside", cliponaxis=False, hovertemplate="%{x}：%{y} 人<extra></extra>")
    fig.update_xaxes(tickangle=0)
    fig.update_yaxes(visible=False)
    return fig


def overview():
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
        head(f"{period}有 {total['people']:,} 人使用" + (f"，{total['rate']:.0f}% 收藏過房源" if total["rate"] is not None else ""))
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
        chart(budget_chart(insights.in_bands(told, insights.BUDGETS)), "budget")
    with three:
        title("從看房到前往 591", "百分比是占看過房源的人")
        steps = insights.funnel(now)
        most = max(1, next(iter(steps.values())))
        st.html('<ol class="funnel">' + "".join(f'<li><span>{n}</span><b>{v:,} 人</b><em>{v / most * 100:.0f}%</em><i style="width:{v / most * 100:.1f}%"></i></li>' for n, v in steps.items()) + "</ol>")


def equipment_chart(rates):
    fig = _figure(24 + 52 * len(rates), l=4, r=20, t=8, b=8)
    for name, (without, have) in rates.items():
        fig.add_scatter(x=[without, have], y=[name, name], mode="lines", line=dict(color=LIGHT, width=3), hoverinfo="skip")
    for i, (color, say) in enumerate([("#8fa9c4", "沒有或沒寫"), (MAIN, "有")]):
        other = [v[1 - i] for v in rates.values()]
        mine = [v[i] for v in rates.values()]
        fig.add_scatter(x=mine, y=list(rates), mode="markers+text", marker=dict(size=13, color=color), text=[f"{v:.1f}" for v in mine], textposition=["middle right" if a > b or a == b and i else "middle left" for a, b in zip(mine, other)],
                        textfont=dict(size=14, color=INK), cliponaxis=False, hovertemplate="%{y}" + say + "：%{x:.1f}%<extra></extra>")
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


def waiting(name, what, when):
    """還沒有資料的頁面：說明之後會有什麼、缺什麼。"""
    head(name, switch=False)
    st.html(f'<div class="empty"><h2>還沒有資料</h2><p>{ui.e(when)}</p><h3>之後會看到</h3><ul>' + "".join(f"<li>{ui.e(x)}</li>" for x in what) + "</ul></div>")


def mood_homes_page():
    waiting("什麼房源、什麼價格，讓人改變心情", ["陽台、採光、電梯和裝潢，哪一種讓人看了比較開心", "知道租金和 AI 合理租金後，喜好怎麼變", "表情和自己填的喜好一不一致"], "要等真人體驗看房模式後才有結果。表情不用模擬資料代替。")


def strategy_page():
    waiting("選一群人，讓 AI 依數字給建議", ["這群人要什麼", "可以怎麼做", "廣告文案"], "還沒有接上 Gemini。接上後只送各群的統計數字，不送個人資料。")


def trial_page():
    waiting("三種推薦方式，哪一種最合心意", ["條件篩選、加上偏好和行為、再加上表情，哪一種評分比較高", "推薦的房源裡，有多少想收藏", "每個人的評分是不是同一個方向"], "要等真人評分後才有結果。每個人三種都評，順序打散，也不會先說是哪一種。")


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
