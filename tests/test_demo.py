"""公開示範版：虛構房源、每位訪客各自的收藏、不碰 591 和 AI。"""

import json
import re
import sqlite3
import subprocess
import sys

import pandas as pd
import pytest
import streamlit as st
from streamlit.testing.v1 import AppTest

from rentwise import favorites, paths, predict, risk_ai, store, ui

DEMO_DB, DEMO_MODEL = paths.ROOT / "demo" / "demo.db", paths.ROOT / "demo" / "rent_model.joblib"


@pytest.fixture
def demo(tmp_path, monkeypatch):
    monkeypatch.setattr(paths, "DEMO", True)
    monkeypatch.setattr(paths, "FAKE", True)
    monkeypatch.setattr(paths, "APP_DB", DEMO_DB)
    monkeypatch.setattr(paths, "MODEL_FILE", DEMO_MODEL)
    monkeypatch.setattr(paths, "FAVORITES_DB", tmp_path / "favorites.db")
    monkeypatch.setattr(risk_ai, "CACHE_DB", tmp_path / "ai.db")
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    bundle = predict.load_model(DEMO_MODEL)
    monkeypatch.setattr(predict, "load_model", lambda *a: bundle)
    return tmp_path


def open_app(mine=None, **query):
    st.cache_resource.clear()
    at = AppTest.from_file(str(paths.ROOT / "app.py"), default_timeout=60)
    if mine is not None:
        at.session_state[favorites.MINE] = mine
    for k, v in query.items():
        at.query_params[k] = v
    at.run()
    assert not at.exception, at.exception
    return at


def everything(at):
    """畫面上所有看得到的文字。"""
    html = "\n".join(x.proto.body for x in at.get("html") if "<style>" not in x.proto.body)
    return re.sub(r'(src|href)="[^"]*"', "", html) + "\n".join(x.value for x in at.caption) + "\n".join(x.label for x in at.button)


@pytest.fixture(scope="module")
def raw():
    with sqlite3.connect(DEMO_DB) as db:
        out = pd.read_sql("SELECT * FROM listings", db)
    db.close()
    return out


# ---------- 資料 ----------

def test_demo_data_is_clearly_invented(raw):
    assert raw["address"].str.contains("虛構地址").all() and (raw["url"] == "").all()
    assert raw["images"].map(json.loads).explode().str.startswith("https://images.unsplash.com/photo-").all()
    assert not raw["description"].str.contains(r"09\d\d|LINE|591", regex=True, case=False).any()
    with sqlite3.connect(DEMO_DB) as db:
        assert {x[0] for x in db.execute("SELECT name FROM sqlite_master")} == {"listings", "predictions", "rent_index"}
    db.close()


def test_demo_data_shows_every_feature():
    df = store.load(DEMO_DB)
    assert set(df["kind"]) == set(store.KINDS) and set(df["city"]) == set(store.CITIES)
    assert df["subsidy"].nunique() >= 4 and df["roommates"].nunique() >= 4
    for flag in ("below_market", "above_market", "is_rooftop_addition", "can_pet"):
        assert df[flag].sum() >= 10, flag
    assert (df["social_housing"] == "社會住宅").sum() >= 5


# ---------- 畫面 ----------

@pytest.mark.parametrize("query", [{}, {"view": "地圖"}, {"page": "market"}, {"page": "saved"}, {"id": "9000001"}, {"id": "1"}])
def test_every_page_is_marked_and_never_mentions_591(demo, query):
    text = everything(open_app(mine=[], **query))
    assert "示範資料" in text and "591" not in text


def test_all_listings_read_naturally_without_591(demo, raw):
    from rentwise import costs, risk, subsidy
    df = store.load(DEMO_DB)
    for _, line in df.iterrows():
        f = store.record(line)
        month = costs.monthly(f)
        for html in (ui.findings(risk.analyze(f["description"], f["title"], f)), ui.subsidy_box(subsidy.notice(f)), ui.cost_box(f, month, costs.move_in(f, month["people"])), ui.facts(f)):
            assert "591" not in re.sub(r'(src|href)="[^"]*"', "", html), f["id"]


def test_detail_has_no_source_link_and_no_ai(demo):
    at = open_app(mine=[], id="9000001")
    assert not at.get("link_button") and not [b for b in at.button if "重新分析" in b.label]
    assert "未開放 AI" in everything(at)


def test_advice_ranks_without_ai(demo):
    ids = store.load(DEMO_DB)["id"].head(3).tolist()
    at = open_app(mine=[[n, "2026-12-23", 9000, "x", 1] for n in ids], page="saved")
    assert "未開放 AI 推薦理由" in everything(at) and not at.text_input and not [b for b in at.button if b.label == "查看 AI 推薦理由"]


def test_ai_appears_only_with_a_key_on_the_host(demo, monkeypatch):
    monkeypatch.setattr(risk_ai, "dotenv_values", lambda *a: {"GEMINI_API_KEY": "本機的"})
    assert risk_ai.api_key() is None                 # 示範版不讀本機的 .env
    monkeypatch.setenv("GEMINI_API_KEY", "主機的")
    assert risk_ai.api_key() == "主機的"
    at = open_app(mine=[], id="9000001")
    assert [b for b in at.button if "重新分析" in b.label] and "未開放 AI" not in everything(at)


ANSWER = risk_ai.AiResult(summary="好", positives=[], findings=[], tips=[])


def ask(n, called):
    return risk_ai.remembered(f"d{n}", risk_ai.AiResult, "p", "k", lambda *a: (called.append(n), (ANSWER, "m"))[1])


def test_ai_turns_are_limited(demo, monkeypatch):
    called, clock = [], [1_000_000.0]
    monkeypatch.setattr(risk_ai.time, "time", lambda: clock[0])
    monkeypatch.setattr(risk_ai, "DEMO_DAY", 7)
    for n in range(5):
        ask(n, called)
    with pytest.raises(risk_ai.AiUnavailable, match="一分鐘後"):
        ask(5, called)
    ask(0, called)                                   # 問過的讀存檔，不受限制
    clock[0] += 61
    ask(5, called), ask(6, called)
    with pytest.raises(risk_ai.AiUnavailable, match="明天"):
        ask(7, called)
    clock[0] += 86_400
    ask(7, called)
    assert called == [0, 1, 2, 3, 4, 5, 6, 7]


def test_browsing_uses_no_ai_turns(demo, monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "k")
    monkeypatch.setattr(risk_ai, "_take_turn", lambda db: pytest.fail("只是瀏覽，不該算次數"))
    open_app(mine=[], id="9000001")


def test_real_version_has_no_turn_limit(tmp_path, monkeypatch):
    monkeypatch.setattr(risk_ai, "CACHE_DB", tmp_path / "ai.db")
    called = []
    for n in range(risk_ai.DEMO_MINUTE + 3):
        ask(n, called)
    assert len(called) == risk_ai.DEMO_MINUTE + 3


def test_real_version_is_unchanged():
    assert paths.DEMO is False and paths.APP_DB == paths.ROOT / "data" / "app.db"
    assert ui.e("591 欄位") == "591 欄位" and "591 租屋網" in ui.footer("今天")
    assert store.photos({"images": '["https://img1.591.com.tw/a.jpg"]'}) == ["https://img1.591.com.tw/a.jpg!1000x.water2.jpg"]


# ---------- 每位訪客自己的收藏 ----------

@pytest.fixture
def visitor(demo, monkeypatch):
    state = {}
    monkeypatch.setattr(favorites.st, "session_state", state)
    return state


def test_favourites_stay_with_the_visitor(demo, visitor, monkeypatch):
    assert not favorites.ready() and favorites.for_browser() is None and favorites.saved() == {}
    favorites.restore("[]")
    assert favorites.ready() and favorites.toggle(5, 9000, "雅房") is True
    assert favorites.saved()[5]["title"] == "雅房" and favorites.saved()[5]["compared"]
    kept = favorites.for_browser()
    monkeypatch.setattr(favorites.st, "session_state", {})          # 另一位訪客
    assert favorites.saved() == {}
    favorites.restore(kept)                                          # 同一個瀏覽器再開一次
    assert favorites.saved()[5]["rent"] == 9000
    assert favorites.toggle(5) is False and favorites.for_browser() == "[]"
    assert not paths.FAVORITES_DB.exists()                           # 主機上不留資料


@pytest.mark.parametrize("bad", ["", "壞掉", "{}", "null", "[1, null]", '[["1", "t", 1, "x", 1]]', '[[-1, "t", 1, "x", 1]]', '[[1, "t", "9", "x", 1]]', '[[1, "t", 1, {}, 1]]', '[[1, "t", 1, "x", 7]]', None])
def test_restore_ignores_broken_content(visitor, bad):
    favorites.restore(bad)
    assert favorites.saved() == {}


def test_restore_keeps_the_limits(visitor):
    favorites.restore(json.dumps([[n, "t", 1, "字" * 999, 1] for n in range(1, 400)]))
    kept = favorites.saved()
    assert len(kept) == favorites.LIMIT and sum(x["compared"] for x in kept.values()) == favorites.MOST and len(kept[1]["title"]) == 200


def test_saved_page_waits_for_the_browser(demo):
    assert "正在讀取你的收藏" in everything(open_app(page="saved"))


# ---------- 入口 ----------

def test_entry_file_starts_the_demo():
    """用另一個程序開 demo/app.py，確認它自己會切到示範模式。"""
    code = ("from streamlit.testing.v1 import AppTest\nat = AppTest.from_file('demo/app.py', default_timeout=90).run()\n"
            "assert not at.exception, at.exception\nfrom rentwise import paths\nassert paths.DEMO and paths.APP_DB.name == 'demo.db'\n"
            "assert any('虛構' in x.proto.body for x in at.get('html'))\nimport sys\nassert not {'cv2', 'av', 'rentwise.backstage'} & set(sys.modules)\nat.run()\nassert not at.exception, at.exception")
    done = subprocess.run([sys.executable, "-X", "utf8", "-c", code], cwd=paths.ROOT, capture_output=True, text=True, encoding="utf-8", timeout=150)
    assert done.returncode == 0, done.stderr[-1500:]


# ---------- 更新 ----------

def test_public_site_survives_an_update_without_restart():
    """主機只換檔案、不重開：舊模組少了新名稱，網站仍要能開。"""
    code = """
import os
os.environ["RENTWISE_DEMO"] = "1"
from rentwise import live, store
os.environ.pop(live.KEY, None)
del store.TOTAL_MIN
from streamlit.testing.v1 import AppTest
at = AppTest.from_file("demo/app.py", default_timeout=60).run()
assert not at.exception, at.exception
import sys
kept = sys.modules["rentwise.store"]
assert kept is not store and kept.TOTAL_MIN
at.run()
assert not at.exception and sys.modules["rentwise.store"] is kept
"""
    done = subprocess.run([sys.executable, "-c", code], cwd=paths.ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace")
    assert done.returncode == 0, done.stderr[-2000:]
