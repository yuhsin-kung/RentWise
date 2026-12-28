"""市場動態：這幾天新刊登、下架、降價各有多少。

下架只算剛消失的。電腦關機幾天後再開，會一次補認出一大批早就不見的房源，算進「今天下架」會誤導。
消失也不等於租出去，畫面上一律寫「下架」，不寫「成交」。
"""

import sqlite3
from contextlib import closing

import numpy as np
import pandas as pd

from rentwise import market, paths
from rentwise.ui import e, number

DAYS = 7
FRESH = 2                # 天；最後一次看到之後這麼久以內認出下架，才算那一天下架的
BANDS = [(0, 8000, "8,000 元以下"), (8000, 12_000, "8,000～12,000 元"), (12_000, 18_000, "12,000～18,000 元"), (18_000, 30_000, "18,000～30,000 元"), (30_000, 1e9, "超過 30,000 元")]
ENOUGH = 50


def tally(listings, events):
    """每天每區各有幾間。清洗時算好，因為公開的房源檔裡沒有已經下架的。"""
    base = listings[(listings[["is_duplicate", "is_outlier", "is_commercial"]] == 0).all(axis=1)]
    posted = pd.DataFrame({"day": base["posted_at"].str[:10], "event": "posted", "district": base["district"]})
    mine = events.merge(base[["id", "district", "last_seen_at"]], on="id")
    waited = pd.to_datetime(mine["at"], errors="coerce") - pd.to_datetime(mine["last_seen_at"], errors="coerce")
    gone = mine[(mine["event"] == "gone") & (waited <= pd.Timedelta(days=FRESH))]
    cut = mine[(mine["event"] == "price") & (mine["rent"] < mine["old_rent"])]
    rows = pd.concat([posted, *(pd.DataFrame({"day": x["at"].str[:10], "event": name, "district": x["district"]}) for name, x in (("gone", gone), ("cut", cut)))])
    rows = rows.dropna(subset="day")
    since = str((pd.Timestamp(rows["day"].max()) - pd.Timedelta(days=30)).date()) if len(rows) else ""
    return rows[rows["day"] >= since].groupby(["day", "event", "district"]).size().rename("total").reset_index()


def read(path):
    """市場動態的資料。舊的房源檔和示範版沒有，回傳 None。"""
    try:
        with closing(sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True, timeout=15)) as db:
            out = pd.read_sql("SELECT * FROM pulse", db)
    except (sqlite3.Error, pd.errors.DatabaseError):
        return None
    return out if len(out) else None


def by_day(table, event, today):
    days = [str(x.date()) for x in pd.date_range(end=today, periods=DAYS)]
    return table[table["event"] == event].groupby("day")["total"].sum().reindex(days, fill_value=0)


def cut_share(df):
    """各租金區間有多少比例最近降過價。"""
    was = df["previous_rent"].where(df["price_drop"] == 1, df["rent"]).astype(float)          # 用降價前的租金分區間
    rows = [(name, int(((was > a) & (was <= b)).sum()), int(((was > a) & (was <= b) & (df["price_drop"] == 1)).sum())) for a, b, name in BANDS]
    return [(name, cut / total * 100, cut) for name, total, cut in rows if total >= ENOUGH]


def figures(table, today, clock, total):
    out, day = "", f"{int(today[5:7])}/{int(today[8:10])}"          # 過了午夜還沒更新時，寫「今天」會讓人誤會
    for event, name in (("posted", "刊登"), ("gone", "下架"), ("cut", "降價")):
        days = by_day(table, event, today)
        out += f"<p>{day} {name}<b>{number(days.iloc[-1])}<small>間</small></b></p>"
    return f'<div class="figures">{out}<p>目前刊登<b>{number(total)}<small>間</small></b></p></div><p class="note">{day} 的數字統計到 {e(clock)}。</p>'


def days_chart(table, today):
    """每天刊登幾間。今天還沒過完，用淺色。"""
    days = by_day(table, "posted", today)
    names = [f"{int(x[5:7])}/{int(x[8:])}" for x in days.index]
    fig = market._figure(280, t=30)
    fig.add_bar(x=names, y=days, width=.62, marker=dict(color=[market.MAIN] * (DAYS - 1) + [market.LIGHT], cornerradius=4), text=[f"{v:,}" for v in days], textposition="outside", textfont=dict(size=14, color=market.INK),
                cliponaxis=False, hovertemplate="%{x} 刊登 %{y:,} 間<extra></extra>")
    fig.update_xaxes(type="category", tickangle=0)
    fig.update_yaxes(visible=False)
    return fig


def areas(table, today, most=8):
    """這一週刊登最多的行政區。"""
    since = str((pd.Timestamp(today) - pd.Timedelta(days=DAYS - 1)).date())
    return table[(table["event"] == "posted") & (table["day"] >= since)].groupby("district")["total"].sum().sort_values(ascending=False).head(most)
