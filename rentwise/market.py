"""市場行情頁的統計和圖表。

一次只看一種房型：混在一起算會誤導，某區整層住家多，中間價就會高。
社會住宅和已扣掉補助的開價不算。全部用開價，不是成交價。
"""

import re
import sqlite3

import numpy as np
import pandas as pd

from rentwise.rent_map import ENOUGH
from rentwise.social_housing import CONFIRMED
from rentwise.walk import SPEED

INK, SOFT, LINE, MAIN, LIGHT, ALERT = "#1f2a36", "#566473", "#e3e9ef", "#2a5b93", "#c3d3e4", "#b0480f"
FONT = "Noto Sans TC, sans-serif"
BIN = {"整層住家": 5000}          # 其他房型每 1,000 元一格
BANDS = [(0, 5, "5 分鐘內"), (5, 10, "5～10 分鐘"), (10, 15, "10～15 分鐘"), (15, 1e9, "15 分鐘以上")]
FLOORS = [(-9, 0, "地下室"), (1, 1, "1 樓"), (2, 2, "2 樓"), (3, 3, "3 樓"), (4, 4, "4 樓"), (5, 5, "5 樓"), (6, 9, "6～9 樓"), (10, 999, "10 樓以上")]
ROOFTOP = "頂樓加蓋"
ROADS = 15                        # 路段最多列幾條
OTHER = "#c9822a"
DOTS = 700                        # 散佈圖最多畫幾間，太多會變成一團
CONFIG = {"displayModeBar": False, "scrollZoom": False, "doubleClick": False}


def fair(df, kind=None, city=None, districts=()):
    out = df[(df["social_housing"] != CONFIRMED) & ~df["after_subsidy"].astype(bool)]
    for column, chosen in (("kind", kind), ("city", city)):
        if chosen:
            out = out[out[column] == chosen]
    return out[out["district"].isin(districts)] if districts else out


def summary(rent):
    q1, middle, q3 = rent.quantile([.25, .5, .75])
    return {"total": len(rent), "low": round(q1, -2), "middle": round(middle, -2), "high": round(q3, -2)}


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
    out = groups.quantile([.25, .5, .75]).unstack().set_axis(["low", "middle", "high"], axis=1).assign(total=groups.size())
    return out[out["total"] >= ENOUGH].round({"low": -1, "middle": -1, "high": -1}).sort_values("middle").reset_index()


def road_of(text):
    """只留到「路、街、大道」和「段」，同一條路的巷弄算在一起。"""
    found = re.match(r".+?(?:大道|路|街)(?:.段)?", str(text or ""))
    return found[0] if found else None


def roads_table(df):
    """各路段的中間價，只列房源最多的幾條。"""
    road = df["road"].map(road_of)
    name = df["district"] + " " + road if df["district"].nunique() > 1 else road
    here = df.assign(city="", district=name)[road.notna()]
    if here.empty:
        return pd.DataFrame(columns=["city", "district", "low", "middle", "high", "total"])
    return districts_table(here).nlargest(ROADS, "total").sort_values("middle").reset_index(drop=True)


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
    groups = [share[~top & (df["has_elevator"] == 1)], share[~top & (df["has_elevator"] == 0)], share[top]]
    if min(len(groups[0]), len(groups[1])) < 20:
        return "樣本較少，暫時無法比較差異。"
    lift, stairs, roof = (x.median() for x in groups)
    gap = lift / stairs - 1
    text = f"在同一行政區內，有電梯房源的租金約高出 {gap * 100:.0f}%。" if gap >= .03 else "在同一行政區內，有無電梯的房源租金差異不大。"
    if len(groups[2]) >= 20 and roof / stairs < .97:
        text += f"頂樓加蓋的租金比一般無電梯房源低約 {(1 - roof / stairs) * 100:.0f}%。"
    return text


def walk_table(df):
    """走到捷運的時間和中間價。same 是和同一區中間價相比的比例，用來排除「遠的多半在便宜的區」。"""
    here = df.dropna(subset=["walk_m"])
    minutes, share = here["walk_m"] / SPEED, here["rent"] / here.groupby("district")["rent"].transform("median")
    rows = []
    for low, high, name in BANDS:
        inside = (minutes > low if low else minutes >= 0) & (minutes <= high)
        if inside.sum() >= ENOUGH:
            rows.append({"name": name, "middle": here.loc[inside, "rent"].median().round(-2), "total": int(inside.sum()), "same": float(share[inside].median())})
    return pd.DataFrame(rows, columns=["name", "middle", "total", "same"])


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
            yes = lambda c: float((x[c] == 1).mean())
            rows.append({"kind": kind, **summary(x["rent"]), "ping": round(float(x["ping"].median()), 1), "subsidy": yes("can_subsidy"), "cook": yes("can_cook"), "pet": yes("can_pet"), "lift": yes("has_elevator")})
    return sorted(rows, key=lambda r: r["middle"])


def rent_index(path):
    """台北市政府的住宅租金指數（全市）。沒有這張表就回傳空的。"""
    with sqlite3.connect(path) as db:
        if not db.execute("SELECT 1 FROM sqlite_master WHERE name='rent_index'").fetchone():
            return pd.DataFrame(columns=["season", "rent_index"])
        out = pd.read_sql("SELECT season, rent_index FROM rent_index WHERE kind='全市'", db)
    return out.sort_values("season", ignore_index=True)


# ---------- 一句話結論 ----------

def walk_words(table):
    if len(table) < 2:
        return "樣本較少，暫時無法比較差異。"
    near, far = table.iloc[0], table.iloc[-1]
    raw, same = 1 - far["middle"] / near["middle"], 1 - far["same"] / near["same"]
    if raw < .03:
        return f"步行 {far['name']}的房源，租金未低於步行 {near['name']}的房源。"
    text = f"步行 {far['name']}的房源，租金中位數比步行 {near['name']}的房源低 {raw * 100:.0f}%。"
    if same < .03:
        return text + "距捷運站較遠的房源多位於租金較低的區域。若只比較同一行政區，差異就不明顯。"
    if abs(raw - same) < .005:           # 只看一個區時，兩個數字本來就一樣
        return text
    return text + (f"距捷運站較遠的房源也常位於租金較低的區域。若只比較同一行政區，租金僅低約 {same * 100:.0f}%。" if same < raw - .03 else "若只比較同一行政區，租金差距仍與整體結果相近。")


def size_words(trend):
    if not trend:
        return "樣本較少，暫時無法判斷兩者的關聯。"
    if trend["r"] < .3:
        return "目前資料中，坪數與租金的關聯較弱。建議一併比較地點與設備。"
    return f"坪數每增加 1 坪，月租金平均高出約 {round(trend['slope'], -1):,.0f} 元。" + ("即使坪數相同，租金仍可能有明顯差距。" if trend["r"] < .7 else "")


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
    ticks = [t for t in range(0, rows[-1][0] + 1, step * 5) if t >= rows[0][0] and (last is None or last - t > step * 2.5)]
    fig.update_xaxes(tickangle=0, tickvals=ticks + ([last] if last else []), ticktext=[f"{t:,}" for t in ticks] + ([f"超過<br>{rows[-1][0]:,}"] if last else []))
    fig.update_yaxes(showgrid=True, gridcolor=LINE, nticks=5, title="房源數")
    if rows[0][0] < budget < (rows[-1][0] if last else rows[-1][1]):
        fig.add_vline(x=budget, line=dict(color=INK, width=1.5))
        fig.add_annotation(x=budget, y=1, yref="paper", yanchor="bottom", text=f"預算 {budget:,} 元", showarrow=False, font=dict(size=14, color=INK))
    return fig


def district_chart(table, chosen=(), unit="元"):
    """橫條是中間一半的範圍，圓點是中間價。選到的區用深色。"""
    rows = table.iloc[::-1]
    fig = _figure(56 + 26 * len(rows), t=8)
    on = [not chosen or d in chosen for d in rows["district"]]
    info = list(zip(rows["low"], rows["high"], rows["middle"], rows["total"]))
    tip = f"%{{y}}<br>中位數 %{{customdata[2]:,.0f}} {unit}<br>中間 50% 的租金落在 %{{customdata[0]:,.0f}}～%{{customdata[1]:,.0f}} {unit}<br>共 %{{customdata[3]}} 間<extra></extra>"
    fig.add_bar(orientation="h", y=rows["district"], base=rows["low"], x=rows["high"] - rows["low"], width=.42, marker=dict(color=LIGHT, cornerradius=4), customdata=info, hovertemplate=tip)
    fig.add_scatter(y=rows["district"], x=rows["middle"], mode="markers", marker=dict(size=11, color=[MAIN if x else "#86a3c2" for x in on], line=dict(color="#fff", width=2)), customdata=info, hovertemplate=tip)
    fig.update_xaxes(showgrid=True, gridcolor=LINE, tickformat=",", side="top", nticks=6, rangemode="tozero")
    fig.update_yaxes(tickfont=dict(size=14, color=INK), ticksuffix="  ", dtick=1)
    return fig


def walk_chart(table):
    fig = _figure(240, t=8)
    rows = table.iloc[::-1]
    fig.add_bar(orientation="h", y=rows["name"], x=rows["middle"], width=.42, marker=dict(color=MAIN, cornerradius=4), text=[f"{x:,.0f} 元" for x in rows["middle"]], textposition="outside",
                textfont=dict(size=14, color=INK), cliponaxis=False, customdata=rows["total"], hovertemplate="%{y}<br>中位數 %{x:,.0f} 元<br>共 %{customdata:,} 間<extra></extra>")
    fig.update_xaxes(visible=False, range=[0, table["middle"].max() * 1.25])
    fig.update_yaxes(tickfont=dict(size=14, color=INK), ticksuffix="  ")
    return fig


def floor_chart(table):
    order = [n for *_, n in FLOORS] + [ROOFTOP]
    names = [n for n in order if n in set(table["name"])][::-1]
    fig = _figure(90 + 34 * len(names), t=36)
    for lift, label, color in ((1, "有電梯", MAIN), (0, "無電梯", OTHER)):
        rows = table[table["lift"] == lift]
        fig.add_scatter(x=rows["middle"], y=rows["name"], mode="markers", name=label, marker=dict(size=13, color=color, symbol="circle" if lift else "diamond", line=dict(color="#fff", width=2)),
                        customdata=rows["total"], hovertemplate="%{y}・" + label + "<br>中位數 %{x:,.0f} 元<br>共 %{customdata:,} 間<extra></extra>")
    fig.update_layout(showlegend=True, legend=dict(orientation="h", x=0, y=1, yanchor="bottom", font=dict(size=14), itemclick=False, itemdoubleclick=False))
    fig.update_xaxes(showgrid=True, gridcolor=LINE, tickformat=",", nticks=6, rangemode="tozero", title="中位數（元）")
    fig.update_yaxes(categoryorder="array", categoryarray=names, showgrid=True, gridcolor=LINE, tickfont=dict(size=14, color=INK), ticksuffix="  ")
    return fig


def size_chart(here, trend, name):
    dots = here.sample(min(DOTS, len(here)), random_state=1)
    fig = _figure(360, t=8)
    fig.add_scatter(x=dots["ping"], y=dots["rent"], mode="markers", marker=dict(size=8, color=MAIN, opacity=.32), customdata=[[int(n), name(t), d] for n, t, d in zip(dots["id"], dots["title"], dots["district"])],
                    selected=dict(marker=dict(color=ALERT, opacity=1, size=13)), unselected=dict(marker=dict(opacity=.32)),
                    hovertemplate="%{customdata[1]}<br>%{customdata[2]}・%{x:.4~g} 坪<br>%{y:,} 元<extra></extra>")
    if trend:
        ends = np.array([here["ping"].min(), here["ping"].max()])
        fig.add_scatter(x=ends, y=trend["base"] + trend["slope"] * ends, mode="lines", line=dict(color=INK, width=2), hoverinfo="skip")
    fig.update_layout(clickmode="event+select", hovermode="closest")
    fig.update_xaxes(title="坪數", showgrid=True, gridcolor=LINE, nticks=8)
    fig.update_yaxes(title="每月租金（元）", tickformat=",", showgrid=True, gridcolor=LINE, nticks=6, rangemode="tozero")
    return fig


def index_chart(table):
    fig = _figure(280, r=64)
    names = [season_name(x) for x in table["season"]]
    fig.add_scatter(x=table.index, y=table["rent_index"], mode="lines", line=dict(color=MAIN, width=2), customdata=names, hovertemplate="%{customdata}<br>指數 %{y:.1f}<extra></extra>")
    ends = [0, len(table) - 1]
    fig.add_scatter(x=ends, y=table["rent_index"].iloc[ends], mode="markers+text", marker=dict(size=9, color=MAIN, line=dict(color="#fff", width=2)), text=[f"{table['rent_index'].iloc[i]:.0f}" for i in ends],
                    textposition="top center", textfont=dict(size=15, color=INK), hoverinfo="skip", cliponaxis=False)
    firsts = [i for i, s in enumerate(table["season"]) if s.endswith("Q1")]
    fig.update_layout(hovermode="x")
    fig.update_xaxes(tickvals=firsts, ticktext=[table['season'][i].split('Q')[0] for i in firsts], tickangle=0, title="民國年", showspikes=True, spikemode="across", spikethickness=1, spikecolor="#8a97a5", spikedash="solid")
    fig.update_yaxes(showgrid=True, gridcolor=LINE, nticks=5)
    return fig
