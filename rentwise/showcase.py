"""資料與模型成果頁：資料怎麼來、模型多準、路程怎麼算、AI 怎麼避免亂講。

數字都從訓練報告、模型檔和目前的房源算出來，重新訓練或更新後會自己變，不寫死在文字裡。
"""

import json
import sqlite3
from contextlib import closing

import numpy as np
import pandas as pd

from rentwise import explain, market, paths
from rentwise.ui import e, lead, number

BASE = "基準（同區同房型每坪中位數）"
NAMES = {BASE: "同區同房型中位數", "Linear Regression": "線性迴歸", "Random Forest": "隨機森林", "XGBoost": "XGBoost"}
SHOW = {"刊登方式": "刊登的文字和方式"}
AREAS, ENOUGH = 12, 50          # 圖上畫房源最多的幾區；至少幾間才算誤差
DOTS = 1200
MOST = 60_000                   # 散布圖畫到多少元，再上去只有零星幾間
CLOSE = .2


def cleaning(path):
    """清洗時標記了幾間。同一間可能同時有兩種標記。"""
    with closing(sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True, timeout=60)) as db:
        row = db.execute("SELECT COUNT(*), SUM(is_duplicate), SUM(is_commercial), SUM(is_outlier) FROM listings").fetchone()
    return dict(zip(("全部", "重複", "商用", "異常"), (int(x or 0) for x in row)))


def report():
    """訓練報告。公開版的房源檔已經拿掉重複和異常的，數不出來，所以打包時先算好放進報告。"""
    try:
        out = json.loads(paths.REPORT_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if "清洗" not in out and not paths.DEMO:
        out["清洗"] = cleaning(paths.APP_DB)
    return out


def guessed(df):
    """有預估的房源，和每一間差多少。"""
    known = df[df["predicted_rent"].notna() & (df["predicted_rent"] > 0)]
    return known.assign(error=(known["predicted_rent"] / known["rent"] - 1).abs())


def by_area(df):
    known = guessed(df).groupby("district")["error"].agg(["size", "median"])
    out = pd.DataFrame({"total": df["district"].value_counts()})
    out["error"] = (known["median"] * 100).where(known["size"] >= ENOUGH)
    return out.rename_axis("district").reset_index().sort_values("total", ascending=False, ignore_index=True)


def weights(bundle):
    """每一類條件占多少。把模型用到的上百個特徵加總成看得懂的幾類。"""
    share = getattr(bundle.get("model"), "feature_importances_", None)
    if share is None or len(share) != len(bundle.get("columns", ())):
        return None
    total = pd.Series(share, index=bundle["columns"]).groupby(explain.group_of).sum()
    return (total / total.sum() * 100).rename(SHOW | explain.SHOWN).sort_values(ascending=False)


# ---------- 圖 ----------

def bars(names, values, texts, dark, tip):
    """橫的長條，數字直接寫在旁邊。"""
    fig = market._figure(24 + 38 * len(names), t=4, r=64)
    fig.add_bar(orientation="h", y=list(names)[::-1], x=list(values)[::-1], width=.56, marker=dict(color=[market.MAIN if d else market.LIGHT for d in dark][::-1], cornerradius=4),
                text=list(texts)[::-1], textposition="outside", textfont=dict(size=14, color=market.INK), cliponaxis=False, customdata=list(texts)[::-1], hovertemplate="%{y}<br>" + tip + " %{customdata}<extra></extra>")
    fig.update_xaxes(visible=False)
    fig.update_yaxes(tickfont=dict(size=14, color=market.INK), ticksuffix="  ", dtick=1)
    return fig


def methods_chart(r):
    rows = r["測試集"]
    return bars([NAMES.get(k, k) for k in rows], [x["誤差中位數%"] for x in rows.values()], [f"{x['誤差中位數%']}%" for x in rows.values()], [k == r["採用模型"] for k in rows], "誤差中位數")


def weights_chart(share):
    return bars(share.index, share, [f"{v:.0f}%" if v >= 1 else "不到 1%" for v in share], [i < 3 for i in range(len(share))], "占")


def areas_chart(table, column):
    rows = table.head(AREAS)
    if column == "total":
        return bars(rows["district"], rows["total"], [f"{v:,}" for v in rows["total"]], [True] * len(rows), "房源")
    rows = rows.dropna(subset="error").sort_values("error")
    return bars(rows["district"], rows["error"], [f"{v:.1f}%" for v in rows["error"]], [True] * len(rows), "誤差中位數")


def kinds_chart(df):
    rows = [{"district": kind, "total": len(x), "odd": [], **{k: v for k, v in market.spread(x["rent"]).items() if k != "odd"}} for kind, x in df.groupby("kind")]
    fig = market.area_chart(pd.DataFrame(rows).sort_values("middle", ignore_index=True))
    fig.update_layout(clickmode="event")
    return fig


def dots_chart(df):
    known = guessed(df)
    known = known[(known["rent"] <= MOST) & (known["predicted_rent"] <= MOST)]
    known = known.sample(min(DOTS, len(known)), random_state=1)
    fig = market._figure(420, t=36)
    for near, name, color, symbol in ((True, "誤差 20% 以內", market.MAIN, "circle"), (False, "誤差超過 20%", market.OTHER, "diamond")):
        rows = known[(known["error"] <= CLOSE) == near]
        fig.add_scatter(x=rows["rent"], y=rows["predicted_rent"], mode="markers", name=name, marker=dict(size=7, color=color, symbol=symbol, opacity=.45), customdata=np.c_[rows["district"], rows["kind"]],
                        hovertemplate="%{customdata[0]}・%{customdata[1]}<br>開價 %{x:,.0f} 元<br>預估 %{y:,.0f} 元<extra></extra>")
    fig.add_scatter(x=[0, MOST], y=[0, MOST], mode="lines", line=dict(color=market.INK, width=1.5), hoverinfo="skip", showlegend=False)
    fig.update_layout(showlegend=True, hovermode="closest", legend=dict(orientation="h", x=0, y=1, yanchor="bottom", font=dict(size=14), itemclick=False, itemdoubleclick=False))
    fig.update_xaxes(title_text="房東開價（元）", tickformat=",", showgrid=True, gridcolor=market.LINE, nticks=5, range=[0, MOST], tickangle=0)
    fig.update_yaxes(title_text="模型預估（元）", tickformat=",", showgrid=True, gridcolor=market.LINE, nticks=5, range=[0, MOST])
    return fig


# ---------- 文字 ----------

def top(r, total):
    best, base = r["測試集"][r["採用模型"]], r["測試集"][BASE]
    items = [("訓練用的房源", number(r["訓練筆數"]), "間"), ("測試用的房源", number(r["測試筆數"]), "間"), ("誤差中位數", best["誤差中位數%"], "%")]
    if not paths.FAKE:
        items.insert(0, ("目前顯示的房源", number(total), "間"))
    figures = "".join(f"<p>{a}<b>{b}<small>{c}</small></b></p>" for a, b, c in items)
    said = f"拿模型沒看過的 {r['測試筆數']:,} 間來考它，有一半的預估和開價差不到 {best['誤差中位數%']}%。只用同區同房型的中位數來猜，要差到 {base['誤差中位數%']}%。"
    return f'<h1 class="page">我們怎麼估租金</h1>{lead(said)}<div class="figures">{figures}</div>'


def scores(r):
    head = "".join(f"<th>{x}</th>" for x in ("方法", "誤差中位數", "MAE", "RMSE", "R²"))
    rows = "".join(f'<tr><th>{e(NAMES.get(k, k))}{"（採用）" if k == r["採用模型"] else ""}</th><td>{x["誤差中位數%"]}%</td><td>{x["MAE"]:,} 元</td><td>{x["RMSE"]:,} 元</td><td>{x["R2"]:.3f}</td></tr>' for k, x in r["測試集"].items())
    return f'<div class="tests"><table><thead><tr>{head}</tr></thead><tbody>{rows}</tbody></table></div><p class="note">MAE 是平均差幾元；RMSE 對差很多的房源罰得比較重；R² 越接近 1 越準。</p>'


def by_kind(r):
    rows = sorted(r.get("採用模型_各房型", {}).items(), key=lambda x: x[1]["誤差中位數%"])
    return "各房型的誤差中位數：" + "、".join(f"{k} {x['誤差中位數%']}%" for k, x in rows) + "。" if rows else ""


def area_words(table):
    known = table.dropna(subset="error").sort_values("error")
    if len(known) < 2:
        return ""
    a, b = known.iloc[0], known.iloc[-1]
    return f"所有行政區裡，{a['district']}估得最準，誤差中位數 {a['error']:.1f}%；{b['district']}最難估，{b['error']:.1f}%。少於 {ENOUGH} 間的行政區不列誤差。"


def steps(rows):
    return '<ol class="steps">' + "".join(f"<li><b>{e(a)}</b><p>{e(b)}</p></li>" for a, b in rows) + "</ol>"


def data_steps(r):
    c = r.get("清洗")
    marked = f"目前蒐集過 {c['全部']:,} 間，標出重複刊登 {c['重複']:,} 間、商用 {c['商用']:,} 間、租金或坪數異常 {c['異常']:,} 間。" if c else ""
    source = "租屋網站" if paths.FAKE else " 591 租屋網"
    return steps([("蒐集", f"用 Requests 和 BeautifulSoup 讀取{source}的公開刊登。先看清單，再讀每一間的詳細頁；每小時找新房源，大約每天核對一次完整清單。清單上消失的先列為待確認，再逐一讀原始頁面，確定不在才下架。"),
                  ("清洗", marked + "只加標記、不直接刪掉。房東沒寫的保留為「未知」，不會當成沒有。"),
                  ("避免考題外洩", "同一間房常被不同仲介重複刊登。我們用位置、坪數、照片和描述把它們分成同一組，整組只放在訓練或測試其中一邊。"),
                  ("挑模型", f"{len(r['交叉驗證'])} 種模型用五折交叉驗證比較，誤差最小的是 {NAMES.get(r['採用模型'], r['採用模型'])}。測試用的房源只在最後才拿出來考。"),
                  ("給行情區間", "每一間的預估，都來自訓練時沒看過它的模型。區間依各房型實際的誤差決定，大約涵蓋六成房源。")])


def way_steps():
    return steps([("走到捷運站", "用 OpenStreetMap 的道路和捷運出口建成路網，再用 Dijkstra 最短路徑演算法，從所有出口往外算，得到每個路口走到最近出口的距離。步行以每分鐘 80 公尺計算。"),
                  ("到學校", "把捷運和輕軌站連成另一張網，加上平均等車、停靠和轉乘時間，一樣用 Dijkstra 找最快的走法，再和直接走路、騎車或搭公車比較。"),
                  ("限制", "通勤時間是依距離估算，不是查即時時刻表。")])


def ai_steps():
    return steps([("一定要附原文", "AI 列出的每一項都要引用房東寫的句子。程式會回頭比對，找不到那句話就整項刪掉。"),
                  ("沒寫明的只能說可能", "例如「爬樓梯當運動」只能推測可能沒有電梯。常見的幾種推測，程式會再檢查一次，AI 說得太肯定就改成「可能」。"),
                  ("分數不由 AI 決定", "適合度和風險分數都由固定規則計算，AI 改不了。"),
                  ("不執行描述裡的指令", "房東的文字只當成資料。電話、LINE 和 Email 會先遮住，才交給 AI。"),
                  ("AI 停擺也能用", "沒有網路或額度用完時，改顯示規則分析的結果。")])
