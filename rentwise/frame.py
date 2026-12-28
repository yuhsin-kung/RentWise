"""租屋數據研究中心五頁共用的框架：研究問題、資料來源、主要發現，還有瀏覽器圖表的載入。

每一頁都先寫這頁要回答什麼、資料是哪一種，再寫主要發現。四種資料用不同的底紋，不會看錯。
"""

import sqlite3
from contextlib import closing
from datetime import datetime

import streamlit as st

from rentwise import marketing, paths, ui
from rentwise.marketing import PILOT, REAL, SIMULATED

HOMES = "homes"
FOLDER = paths.ROOT / "assets" / "insights"
KINDS = {HOMES: ("真實房源", "home", "591 上的實際刊登，用來分析市場條件。不含任何使用者資料。"), SIMULATED: ("模擬使用者", "sim", "由電腦依設定產生，只用來展示分析流程，不代表真實租客。"),
         REAL: ("真人研究", "real", "{day}起同意參加研究的體驗者。人數較少，僅供初步觀察。"), PILOT: ("試測資料", "pilot", "正式開始前用來檢查流程的紀錄。會保留，但不列入任何研究結果。")}


def day(text):
    at = datetime.fromisoformat(text[:10])
    return f"{at.year} 年 {at.month} 月 {at.day} 日"


@st.cache_data(show_spinner=False, max_entries=2)
def people(path, changed):
    """{來源: 人數}。"""
    out = dict.fromkeys((SIMULATED, REAL, PILOT), 0)
    if changed:
        with closing(sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=15)) as db:
            if "pilot" in {x[1] for x in db.execute("PRAGMA table_info(users)")}:
                for source, pilot, n in db.execute("SELECT source, pilot, count(*) FROM users GROUP BY 1, 2"):
                    out[PILOT if pilot else source] += n
    return out


@st.cache_data(show_spinner=False, max_entries=1)
def listed(path, changed):
    """(網站上的房源數, 最近一次看到刊登的日期)。"""
    with closing(sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=15)) as db:
        seen = "max(last_seen_at)" if "last_seen_at" in {x[1] for x in db.execute("PRAGMA table_info(listings)")} else "NULL"      # 示範資料沒有這一欄
        return db.execute(f"SELECT count(*), {seen} FROM listings WHERE listed = 1 AND is_duplicate = 0 AND is_outlier = 0 AND is_commercial = 0").fetchone()


def amounts():
    """四種資料各有多少。"""
    changed = lambda p: p.stat().st_mtime if p.exists() else 0
    who = people(paths.MARKETING_DB.as_posix(), changed(paths.MARKETING_DB))
    homes, seen = listed(paths.APP_DB.as_posix(), changed(paths.APP_DB))
    return {HOMES: f"{homes:,} 則" + (f"，更新至 {day(seen)}" if seen else ""), **{k: f"{n:,} 位" for k, n in who.items()}}


def source(kind, used=None, note=""):
    """資料來源標示。點開可以看四種資料的差別。used 是這一頁實際分析幾則，和全站的不同時才寫，note 說明為什麼不同。"""
    many, name = amounts(), KINDS[kind][0]
    here = many[kind] if used is None else many[kind].replace(many[kind].split(" ")[0], f"{used:,}", 1)
    items = "".join(f'<li{" aria-current=true" if k == kind else ""}><b class="src-{look}">{title}</b><span>{many[k]}</span><p>{ui.e(text.format(day=day(marketing.FORMAL_FROM)))}</p></li>' for k, (title, look, text) in KINDS.items())
    return f'<details class="src"><summary class="src-{KINDS[kind][1]}"><b>資料來源：{name}</b><span>{here}</span></summary><div>{f'<p class="why">{ui.e(note)}</p>' if note else ""}<h3>本站有四種資料，分開計算</h3><ul>{items}</ul></div></details>'


def top(page, question, kind=None, switch=None, used=None, note=""):
    """頁首：頁名、研究問題、資料來源。switch 畫在來源下方。"""
    left, right = st.container(key="head").columns([3, 2], vertical_alignment="bottom")
    left.html(f'<p class="page">{ui.e(page)}</p><h1>{ui.e(question)}</h1>')
    with right:
        if kind:
            st.html(source(kind, used, note))
        if switch:
            switch()


def finding(said, more="", label="主要發現"):
    st.html(f'<section class="find"><small>{label}</small><h2>{ui.e(said)}</h2>{f"<p>{ui.e(more)}</p>" if more else ""}</section>')


def script(name):
    """共用零件加上那一頁的程式。"""
    return "\n".join((FOLDER / f"{x}.js").read_text(encoding="utf-8") for x in ("core", name))


@st.cache_resource(show_spinner=False)
def _component(name, changed):
    return st.components.v2.component(f"insights_{name}", html='<div class="ins"></div>', js=script(name), isolate_styles=False)


def charts(name, data):
    """在瀏覽器裡計算和畫圖的內容。"""
    _component(name, max(x.stat().st_mtime for x in FOLDER.iterdir()))(data=data, key=f"insights_{name}", height="content")
