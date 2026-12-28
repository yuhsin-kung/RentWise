"""市場行情頁的統計和圖表。

一次只看一種房型：混在一起算會誤導，某區整層住家多，中間價就會高。
社會住宅和已扣掉補助的開價不算。全部用開價，不是成交價。
"""

import re
import sqlite3
from contextlib import closing

import numpy as np
import pandas as pd

from rentwise.rent_map import ENOUGH
from rentwise.social_housing import CONFIRMED
from rentwise.walk import SPEED

INK, SOFT, LINE, MAIN, LIGHT, ALERT = "#22344a", "#586a7e", "#d8e3ec", "#2b4f7c", "#c3d3e4", "#a63c14"
FONT = "Chiron GoRound TC, sans-serif"
BIN = {"整層住家": 5000}          # 其他房型每 1,000 元一格
BANDS = [(0, 5, "5 分鐘內"), (5, 10, "5～10 分鐘"), (10, 15, "10～15 分鐘"), (15, 1e9, "15 分鐘以上")]
FLOORS = [(-9, 0, "地下室"), (1, 1, "1 樓"), (2, 2, "2 樓"), (3, 3, "3 樓"), (4, 4, "4 樓"), (5, 5, "5 樓"), (6, 9, "6～9 樓"), (10, 999, "10 樓以上")]
ROOFTOP = "頂樓加蓋"
FEW = 12                          # 行政區、路段先列房源最多的幾個
OTHER = "#c9822a"
FAR = 30                          # 捷運散佈圖畫到走幾分鐘
DOTS = 700                        # 散佈圖最多畫幾間，太多會變成一團
CONFIG = {"displayModeBar": False, "scrollZoom": False, "doubleClick": False}


LEFT_OUT = ["已確認的社會住宅", "開價已扣補助"]          # 行情不算的刊登，名稱和 store.AVOIDS 一樣，連到搜尋時一起帶過去


def fair(df, kind=None, city=None, districts=()):
    out = df[(df["social_housing"] != CONFIRMED) & ~df["after_subsidy"].astype(bool)]
    for column, chosen in (("kind", kind), ("city", city)):
        if chosen:
            out = out[out[column] == chosen]
    return out[out["district"].isin(districts)] if districts else out


def summary(rent):
    q1, middle, q3 = rent.quantile([.25, .5, .75])
    return {"total": len(rent), "low": round(q1, -2), "middle": round(middle, -2), "high": round(q3, -2)}


def spread(value):
    """箱型圖要的數字。離中間一半超過 1.5 倍四分位距的，另外列成離群值。"""
    q1, middle, q3 = value.quantile([.25, .5, .75])
    low, high = q1 - 1.5 * (q3 - q1), q3 + 1.5 * (q3 - q1)
    inside = value[(value >= low) & (value <= high)]
    return {"low": q1, "middle": middle, "high": q3, "start": inside.min(), "end": inside.max(), "low_line": low, "high_line": high, "odd": sorted(value[(value < low) | (value > high)].tolist())}


def link_of(x, y):
    """相關係數。資料太少或都一樣就算不出來。"""
    known = x.notna() & y.notna()
    return float(np.corrcoef(x[known], y[known])[0, 1]) if known.sum() >= 20 and x[known].nunique() > 1 and y[known].nunique() > 1 else None


def overview(df):
    """市場概況和詳細統計。"""
    rent = df["rent"]
    return {**spread(rent), "total": len(df), "mean": rent.mean(), "each_ping": (rent / df["ping"]).mean(), "ping": df["ping"].mean(), "least": rent.min(), "most": rent.max(), "deviation": rent.std(),
            "by_ping": link_of(df["ping"], rent), "by_walk": link_of(df["walk_m"], rent)}


def affordable(rent, budget):
    """預算內的有幾成。"""
    return float((rent <= budget).mean())


def bins(rent, kind):
    """租金分布。最貴的 5% 併成最後一格，免得圖被拉得很長。回傳 [(起, 迄或 None, 間數)]。

    每格含上限不含下限：開價多半是整數，剛好 15,000 元的要算在「15,000 元以內」。
    """
    step = BIN.get(kind, 1000)
    top = int(np.ceil(rent.quantile(.95) / step) * step)
    start = int(np.ceil(rent.min() / step) - 1) * step
    out = [(a, a + step, int(((rent > a) & (rent <= a + step)).sum())) for a in range(start, top, step)]
    rest = int((rent > top).sum())
    return out + ([(top, None, rest)] if rest else [])


def districts_table(df, per_ping=False):
    """各區的中間價和中間一半的範圍，便宜的在前。樣本太少的不列。"""
    value = (df["rent"] / df["ping"]) if per_ping else df["rent"]
    groups = df.assign(value=value).dropna(subset=["value"]).groupby(["city", "district"])["value"]
    out = pd.DataFrame([{"city": city, "district": name, **spread(x), "total": len(x)} for (city, name), x in groups if len(x) >= ENOUGH], columns=["city", "district", "low", "middle", "high", "start", "end", "odd", "total"])
    return out.round({"low": -1, "middle": -1, "high": -1}).sort_values("middle", ignore_index=True)


def busiest(table):
    """只留房源最多的幾個，順序不變。"""
    return table[table["total"].rank(method="first", ascending=False) <= FEW].reset_index(drop=True)


def road_of(text):
    """只留到「路、街、大道」和「段」，同一條路的巷弄算在一起。"""
    found = re.match(r".+?(?:大道|路|街)(?:.段)?", str(text or ""))
    return found[0] if found else None


def roads_table(df, per_ping=False):
    """各路段的中間價。"""
    road = df["road"].map(road_of)
    name = df["district"] + " " + road if df["district"].nunique() > 1 else road
    here = df.assign(city="", district=name)[road.notna()]
    if here.empty:
        return districts_table(df.head(0))
    return districts_table(here, per_ping)


def floor_table(df):
    """各樓層有電梯和沒電梯的中間價。頂樓加蓋另外算一列。"""
    top, floor = df["is_rooftop_addition"] == 1, df["floor_no"]
    rows = []
    for name, here in [(n, ~top & floor.between(a, b)) for a, b, n in FLOORS] + [(ROOFTOP, top)]:
        for lift in (1, 0):
            rent = df.loc[here & (df["has_elevator"] == lift), "rent"]
            if len(rent) >= ENOUGH:
                rows.append({"name": name, "lift": lift, "middle": rent.median().round(-2), "total": len(rent)})
    return pd.DataFrame(rows, columns=["name", "lift", "middle", "total"])


def floor_words(df):
    """和同一區的中間價比，免得只是反映哪一區貴。"""
    share, top = df["rent"] / df.groupby("district")["rent"].transform("median"), df["is_rooftop_addition"] == 1
    lift, stairs = share[~top & (df["has_elevator"] == 1)], share[~top & (df["has_elevator"] == 0)]
    if min(len(lift), len(stairs)) < 20:
        return "這個範圍的資料不足，無法比較有無電梯的差異。"
    gap = lift.median() / stairs.median() - 1
    return f"同一區裡，有電梯的刊登月租中位數高約 {gap * 100:.0f}%。" if gap >= .03 else f"同一區裡，有電梯的刊登月租中位數低約 {-gap * 100:.0f}%。" if gap <= -.03 else "同一區裡，有無電梯的刊登月租差不多。"


def walk_table(df):
    """走到捷運的時間和中間價。same 是和同一區中間價相比的比例，用來排除「遠的多半在便宜的區」。"""
    here = df.dropna(subset=["walk_m"])
    minutes, share = here["walk_m"] / SPEED, here["rent"] / here.groupby("district")["rent"].transform("median")
    rows = []
    for low, high, name in BANDS:
        inside = (minutes > low if low else minutes >= 0) & (minutes <= high)
        if inside.sum() >= ENOUGH:
            rows.append({"name": name, "from": low, "to": min(high, FAR), "middle": here.loc[inside, "rent"].median().round(-2), "total": int(inside.sum()), "same": float(share[inside].median())})
    return pd.DataFrame(rows, columns=["name", "from", "to", "middle", "total", "same"])


def walk_dots(df):
    """散佈圖要畫的點：走得到的距離內，最貴的 2% 不畫。"""
    here = df.dropna(subset=["walk_m"])
    here = here.assign(walk=here["walk_m"] / SPEED)
    return here[(here["walk"] <= FAR) & (here["rent"] <= here["rent"].quantile(.98))]


def size_trend(df):
    """坪數和租金的直線關係。最大和最貴的 2% 不算，免得幾間豪宅把線拉歪。"""
    here = df.dropna(subset=["ping"])
    here = here[(here["ping"] <= here["ping"].quantile(.98)) & (here["rent"] <= here["rent"].quantile(.98))]
    if len(here) < 30 or here["ping"].nunique() < 5:
        return here, None
    slope, base = np.polyfit(here["ping"], here["rent"], 1)
    return here, {"slope": float(slope), "base": float(base), "r": float(np.corrcoef(here["ping"], here["rent"])[0, 1])}


def kinds_table(df):
    """四種房型並排，給學生先決定要找哪一種。"""
    rows = []
    for kind, x in df.groupby("kind"):
        if len(x) >= ENOUGH:
            rows.append({"kind": kind, **summary(x["rent"]), "ping": round(float(x["ping"].median()), 1), "share": len(x) / len(df)})
    return sorted(rows, key=lambda r: r["middle"])


def rent_index(path):
    """台北市政府的住宅租金指數（全市）。沒有這張表就回傳空的。"""
    with closing(sqlite3.connect(path)) as db:
        if not db.execute("SELECT 1 FROM sqlite_master WHERE name='rent_index'").fetchone():
            return pd.DataFrame(columns=["season", "rent_index"])
        out = pd.read_sql("SELECT season, rent_index FROM rent_index WHERE kind='全市'", db)
    return out.sort_values("season", ignore_index=True)


# ---------- 一句話結論 ----------

def walk_words(table):
    if len(table) < 2:
        return "資料不足，無法判斷關係。"
    near, far = table.iloc[0], table.iloc[-1]
    raw, same = 1 - far["middle"] / near["middle"], 1 - far["same"] / near["same"]
    if raw < .03:
        return f"步行 {far['name']}的刊登月租，沒有低於 {near['name']}的。"
    text = f"步行 {far['name']}的刊登月租中位數，比 {near['name']}的低 {raw * 100:.0f}%。"
    if same < .03:
        return text + "但同一區裡幾乎沒有差別，可能與各區原本的租金高低有關。"
    return text + (f"但同一區裡只低約 {same * 100:.0f}%，可能與各區原本的租金高低有關。" if same < raw / 2 else f"同一區裡也低約 {same * 100:.0f}%。" if abs(raw - same) >= .005 else "")


def size_words(trend):
    if not trend:
        return "資料不足，無法判斷關係。"
    if trend["r"] < .3:
        return "坪數和租金的關係不明顯，地點和設備影響更大。"
    return f"每多 1 坪，租金大約多 {round(trend['slope'], -1):,.0f} 元。"


def season_name(text):
    year, quarter = text.split("Q")
    return f"{int(year)} 年第 {quarter} 季"


# ---------- 畫圖 ----------

def _figure(height, **margin):
    import plotly.graph_objects as go
    fig = go.Figure()
    axis = dict(showgrid=False, zeroline=False, fixedrange=True, tickfont=dict(size=14, color=SOFT), title_font=dict(size=14, color=SOFT), automargin=True)
    fig.update_layout(height=height, margin={**dict(l=8, r=16, t=28, b=8), **margin}, font=dict(family=FONT, size=14, color=INK), plot_bgcolor="#fff", paper_bgcolor="#fff",
                      showlegend=False, dragmode=False, bargap=.12, xaxis=axis, yaxis=axis, hoverlabel=dict(bgcolor="#fff", bordercolor="#8a97a5", font=dict(family=FONT, size=14, color=INK)))
    return fig


def rent_chart(rent, kind, budget):
    """深色是預算內，淺色是超過。"""
    rows, step = bins(rent, kind), BIN.get(kind, 1000)
    fig = _figure(300, r=34)
    names = [f"{a + 1:,}～{b:,} 元" if b else f"超過 {a:,} 元" for a, b, _ in rows]
    fig.add_bar(x=[a + step / 2 for a, _, _ in rows], y=[n for *_, n in rows], width=step * .88, marker=dict(color=[MAIN if b and b <= budget else LIGHT for _, b, _ in rows], cornerradius=3),
                customdata=names, hovertemplate="%{customdata}<br>%{y:,} 間<extra></extra>")
    last = rows[-1][0] + step / 2 if rows[-1][1] is None else None
    wide = step * (10 if len(rows) > 14 else 5)          # 手機很窄，刻度太密會疊在一起
    ticks = [t for t in range(0, rows[-1][0] + 1, wide) if t >= rows[0][0] and (last is None or last - t > wide * .45)]
    fig.update_xaxes(tickangle=0, tickvals=ticks + ([last] if last else []), ticktext=[f"{t:,}" for t in ticks] + ([f"超過<br>{rows[-1][0]:,}"] if last else []))
    fig.update_yaxes(showgrid=True, gridcolor=LINE, nticks=5, title_text="房源數")
    if rows[0][0] < budget < (rows[-1][0] if last else rows[-1][1]):
        fig.add_vline(x=budget, line=dict(color=INK, width=1.5))
        fig.add_annotation(x=budget, y=1, yref="paper", yanchor="bottom", text=f"月租上限 {budget:,} 元", showarrow=False, font=dict(size=14, color=INK))
    return fig


def area_chart(table, unit="元"):
    """每月租金畫箱型圖，每坪租金畫長條。整列都能點，所以最上面鋪一層透明的長條。"""
    rows, boxed = table.iloc[::-1], unit == "元"
    top = float((rows["end"] if boxed else rows["middle"]).max()) * 1.12
    fig = _figure(50 + 36 * len(rows), t=8, r=16 if boxed else 60)
    names = rows["district"]
    if boxed:
        ends = [v for low, high in zip(rows["start"], rows["end"]) for v in (low, high, None)]
        fig.add_scatter(x=ends, y=[n for n in names for _ in range(3)], mode="lines+markers", line=dict(color="#8296ab", width=1), marker=dict(symbol="line-ns-open", size=9, color="#8296ab"), hoverinfo="skip")
        fig.add_bar(orientation="h", y=names, base=rows["low"], x=rows["high"] - rows["low"], width=.5, marker=dict(color=LIGHT, cornerradius=3), hoverinfo="skip")
        odd = [(v, n) for n, values in zip(names, rows["odd"]) for v in values if v <= top]
        fig.add_scatter(x=[v for v, _ in odd], y=[n for _, n in odd], mode="markers", marker=dict(size=6, color="#8296ab", opacity=.55), hoverinfo="skip")
        fig.add_scatter(x=rows["middle"], y=names, mode="markers", marker=dict(symbol="line-ns-open", size=20, color=MAIN, line=dict(width=4)), hoverinfo="skip")
    else:
        fig.add_bar(orientation="h", y=names, x=rows["middle"], width=.46, marker=dict(color=MAIN, cornerradius=4), text=[f"{v:,.0f}" for v in rows["middle"]], textposition="outside", textfont=dict(size=14, color=INK), cliponaxis=False, hoverinfo="skip")
    tips = [f"{r.district}・{r.total:,} 間<br>中位數 {r.middle:,.0f} {unit}<br>中間 50% {r.low:,.0f}～{r.high:,.0f} {unit}" + (f"<br>開價特別高或低 {len(r.odd)} 間" if boxed and r.odd else "") for r in rows.itertuples()]
    clear = dict(marker=dict(opacity=1))
    fig.add_bar(orientation="h", y=names, x=[top] * len(rows), width=.98, marker=dict(color="rgba(255,255,255,0)"), customdata=tips, hovertemplate="%{customdata}<extra></extra>", selected=clear, unselected=clear)
    fig.update_layout(barmode="overlay", clickmode="event+select", hovermode="closest")
    fig.update_xaxes(showgrid=True, gridcolor=LINE, tickformat=",", side="top", nticks=4, range=[0, top])
    fig.update_yaxes(tickfont=dict(size=14, color=INK), ticksuffix="  ", dtick=1)
    return fig


def too_dear(table):
    """超出箱型圖範圍的有幾間。"""
    top = float(table["end"].max()) * 1.12
    return sum(v > top for values in table["odd"] for v in values)


def floor_chart(table):
    order = [n for *_, n in FLOORS] + [ROOFTOP]
    names = [n for n in order if n in set(table["name"])][::-1]
    fig = _figure(90 + 34 * len(names), t=36)
    both = table.pivot(index="name", columns="lift", values="middle").reindex(columns=[0, 1]).dropna()
    fig.add_scatter(x=[v for a, b in both.values for v in (a, b, None)], y=[n for n in both.index for _ in range(3)], mode="lines", line=dict(color=LIGHT, width=3), hoverinfo="skip", showlegend=False)
    for lift, label, color in ((1, "有電梯", MAIN), (0, "無電梯", OTHER)):
        rows = table[table["lift"] == lift]
        fig.add_scatter(x=rows["middle"], y=rows["name"], mode="markers", name=label, marker=dict(size=13, color=color, symbol="circle" if lift else "diamond", line=dict(color="#fff", width=2)),
                        customdata=rows["total"], hovertemplate="%{y}・" + label + "<br>中位數 %{x:,.0f} 元<br>共 %{customdata:,} 間<extra></extra>")
    fig.update_layout(showlegend=True, legend=dict(orientation="h", x=0, y=1, yanchor="bottom", font=dict(size=14), itemclick=False, itemdoubleclick=False))
    fig.update_xaxes(showgrid=True, gridcolor=LINE, tickformat=",", nticks=4, rangemode="tozero", title_text="租金中位數（元）")
    fig.update_yaxes(categoryorder="array", categoryarray=names, showgrid=True, gridcolor=LINE, tickfont=dict(size=14, color=INK), ticksuffix="  ")
    return fig


def dots_chart(here, column, unit, title, name):
    """一個點一間房源，點了可以看是哪一間。"""
    dots = here.sample(min(DOTS, len(here)), random_state=1)
    fig = _figure(360, t=8)
    fig.add_scatter(x=dots[column], y=dots["rent"], mode="markers", marker=dict(size=8, color=MAIN, opacity=.32), customdata=[[int(n), name(t), d] for n, t, d in zip(dots["id"], dots["title"], dots["district"])],
                    selected=dict(marker=dict(color=ALERT, opacity=1, size=13)), unselected=dict(marker=dict(opacity=.32)),
                    hovertemplate="%{customdata[1]}<br>%{customdata[2]}・%{x:.3~g} " + unit + "<br>%{y:,} 元<extra></extra>")
    fig.update_layout(clickmode="event+select", hovermode="closest")
    fig.update_xaxes(title_text=title, showgrid=True, gridcolor=LINE, nticks=8, rangemode="tozero", ticks="outside", ticklen=8, tickcolor="rgba(0,0,0,0)")
    fig.update_yaxes(title_text="每月租金（元）", tickformat=",", showgrid=True, gridcolor=LINE, nticks=6, rangemode="tozero")
    return fig


def size_chart(here, trend, name):
    fig = dots_chart(here, "ping", "坪", "坪數", name)
    if trend and trend["r"] >= .3:
        ends = np.array([here["ping"].min(), here["ping"].max()])
        fig.add_scatter(x=ends, y=trend["base"] + trend["slope"] * ends, mode="lines", line=dict(color=INK, width=3), hoverinfo="skip")
    return fig


def walk_chart(here, table, name):
    """橫線是每一段的租金中位數。"""
    fig = dots_chart(here, "walk", "分鐘", "走到捷運站（分鐘）", name)
    for r in table.to_dict("records"):
        fig.add_scatter(x=[r["from"] + .1, r["to"] - .1], y=[r["middle"]] * 2, mode="lines", line=dict(color=INK, width=4), hoverinfo="skip")
        fig.add_annotation(x=(r["from"] + r["to"]) / 2, y=r["middle"], yanchor="bottom", yshift=4, text=f"<b>{r['middle']:,.0f}</b>", showarrow=False, font=dict(size=14, color=INK), bgcolor="rgba(255,255,255,.82)", borderpad=1)
    fig.update_xaxes(range=[0, FAR], tickvals=list(range(0, FAR + 1, 5)))
    return fig


def kinds_chart(rows, chosen):
    """圓餅圖，選到的房型用深色。"""
    fig = _figure(270, l=100, r=100, t=30, b=30)
    fig.add_pie(labels=[r["kind"] for r in rows], values=[r["total"] for r in rows], sort=False, direction="clockwise", rotation=60,        # 占比小的轉到右邊，字才不會疊在上面被切掉
                marker=dict(colors=[MAIN if r["kind"] == chosen else LIGHT for r in rows], line=dict(color="#fff", width=2)),
                texttemplate="%{label} %{percent:.0%}", textposition="outside", textfont=dict(size=14, color=INK), hovertemplate="%{label}<br>%{value:,} 間，占 %{percent:.0%}<extra></extra>")
    return fig


def index_chart(table):
    fig = _figure(280, r=64)
    names = [season_name(x) for x in table["season"]]
    fig.add_scatter(x=table.index, y=table["rent_index"], mode="lines", line=dict(color=MAIN, width=2), customdata=names, hovertemplate="%{customdata}<br>指數 %{y:.1f}<extra></extra>")
    ends = [0, len(table) - 1]
    fig.add_scatter(x=ends, y=table["rent_index"].iloc[ends], mode="markers+text", marker=dict(size=9, color=MAIN, line=dict(color="#fff", width=2)), text=[f"{table['rent_index'].iloc[i]:.0f}" for i in ends],
                    textposition=["bottom center", "top center"], textfont=dict(size=15, color=INK), hoverinfo="skip", cliponaxis=False)
    firsts = [i for i, s in enumerate(table["season"]) if s.endswith("Q1")]
    fig.update_layout(hovermode="x")
    fig.update_xaxes(tickvals=firsts, ticktext=[table['season'][i].split('Q')[0] for i in firsts], tickangle=0, title_text="民國年", showspikes=True, spikemode="across", spikethickness=1, spikecolor="#8a97a5", spikedash="solid")
    fig.update_yaxes(showgrid=True, gridcolor=LINE, nticks=5, range=[table["rent_index"].min() - 4, table["rent_index"].max() + 4])       # 上下留空間給頭尾的數字
    return fig
