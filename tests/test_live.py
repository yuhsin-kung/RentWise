"""公開版的真實房源：清個資、打包加密、下載更換。"""

import json
import sqlite3
from types import SimpleNamespace

import pandas as pd
import pytest
import requests
from cryptography.fernet import Fernet

from rentwise import live, paths, risk_ai, store, ui


@pytest.mark.parametrize("text", [
    "請電0912-345-678", "0912 345 678", "０９１２３４５６７８", "(02)2345-6789", "專線:2345-6789", "線上 23456789 詢問", "零九一二三四五六七八", "LINE ID:\n@123abcde",
    "賴:room5566", "加我@home-tw", "https://lin.ee/abcd 看更多", "a.b@mail.com", "請找王小姐", "陳大明先生", "聯絡人：林小明"])
def test_contacts_and_names_are_removed(text):
    out = live.scrub(text)
    assert not live.leftovers(out)
    assert not any(x in out for x in ("345", "２３４", "abcde", "5566", "home-tw", "lin.ee", "mail", "王", "陳", "林小明"))


@pytest.mark.parametrize("text", ["租金 12,500 元，押金 25000 元", "2026年12月23日可入住\n近捷運 5 分鐘", "8000-9000 元都有", "限女性，室友三位小姐", "可看房時間 19:00-21:00", "屋主自租，不收服務費"])
def test_ordinary_text_is_kept(text):
    assert live.scrub(text) == text


def test_scrub_keeps_line_breaks_and_merges_marks():
    assert live.scrub("採光好\n0912345678\n@abcdef1\n近公園") == f"採光好\n{live.GONE}\n近公園"
    assert live.scrub(None) is None and live.scrub(float("nan")) is None


@pytest.fixture
def source(tmp_path, monkeypatch):
    """假的 app.db 和模型。"""
    base = dict(district="中正區", title="套房", extra='{"性別": "皆可"}', listed=1, is_duplicate=0, is_outlier=0, is_commercial=0, address="大安區安居街34巷5號3樓")
    rows = [{**base, "id": 1, "description": "近捷運\n請洽王小姐0912345678"}, {**base, "id": 2, "description": "x", "listed": 0}, {**base, "id": 3, "description": None, "is_commercial": 1}]
    with sqlite3.connect(tmp_path / "app.db") as db:
        pd.DataFrame(rows).to_sql("listings", db, index=False)
        pd.DataFrame({"id": [1, 2], "predicted_rent": [1.0, 2.0]}).to_sql("predictions", db, index=False)
        pd.DataFrame({"season": ["a"]}).to_sql("rent_index", db, index=False)
        pd.DataFrame({"x": [1]}).to_sql("moi_rentals", db, index=False)
    db.close()
    (tmp_path / "m.joblib").write_bytes(b"model")
    for name, value in (("APP_DB", tmp_path / "app.db"), ("MODEL_FILE", tmp_path / "m.joblib"), ("FAKE", True), ("DEMO", True), ("REPORT_FILE", paths.REPORT_FILE)):       # 換資料時會改到，測完要還原
        monkeypatch.setattr(paths, name, value)
    monkeypatch.setattr(live, "FOLDER", tmp_path / "live")
    monkeypatch.setattr(live, "_state", {"next": 0.0, "version": None})
    return tmp_path


def rows(path, table="listings"):
    db = sqlite3.connect(path)
    try:
        return pd.read_sql(f"SELECT * FROM {table}", db)
    finally:
        db.close()


def test_export_has_only_what_visitors_may_see(source):
    out = source / "out.db"
    assert live.export(out) == 1
    home = rows(out).iloc[0]
    assert home["id"] == 1 and "王" not in home["description"] and "0912" not in home["description"] and home["address"] == "大安區安居街34巷"
    assert rows(out, "predictions")["id"].tolist() == [1]
    assert set(rows(out, "sqlite_master")["name"]) == {"listings", "predictions", "rent_index"}


def test_export_stops_when_something_is_left(source, monkeypatch):
    monkeypatch.setattr(live, "scrub", lambda s: s)
    with pytest.raises(SystemExit, match="沒有清掉"):
        live.export(source / "out.db")


class Host:
    """假的 GitHub。"""
    def __init__(self, content, version="v1"):
        self.content, self.version, self.gets, self.broken = content, version, 0, False

    def reply(self, content=b""):
        if self.broken:
            raise requests.ConnectionError
        return SimpleNamespace(headers={"ETag": self.version}, content=content, raise_for_status=lambda: None)

    def head(self, *a, **k):
        return self.reply()

    def get(self, *a, **k):
        self.gets += 1
        return self.reply(self.content)


def refresh():
    """網站是在背景換資料，測試等它做完再看。"""
    if work := live.refresh():
        work.join(30)


def test_new_listings_are_ready_before_visitors_see_them(source, monkeypatch):
    """之後的更新在背景做，整理好才換；整理失敗就維持原本的。"""
    key = Fernet.generate_key()
    host, clock, seen = Host(live.pack(key)[0]), [1000.0], []
    monkeypatch.setattr(live.requests, "head", host.head)
    monkeypatch.setattr(live.requests, "get", host.get)
    monkeypatch.setattr(live.time, "time", lambda: clock[0])
    monkeypatch.setattr(store, "ready", lambda path: seen.append((path, paths.APP_DB)))
    monkeypatch.setenv(live.KEY, key.decode())
    refresh()
    first = paths.APP_DB
    assert not seen                                   # 第一次開站沒有舊資料可看，直接換
    host.version, clock[0] = "v2", clock[0] + live.CHECK + 1
    refresh()
    assert [old for _, old in seen] == [first] and paths.APP_DB == seen[0][0] != first

    def broken(path):
        raise ValueError("整理失敗")
    monkeypatch.setattr(store, "ready", broken)
    now, host.version, clock[0] = paths.APP_DB, "v3", clock[0] + live.CHECK + 1
    refresh()
    assert paths.APP_DB == now


def test_refresh_swaps_in_real_listings(source, monkeypatch):
    monkeypatch.setattr(store, "ready", lambda path: None)
    key = Fernet.generate_key()
    content, count = live.pack(key)
    assert count == 1 and b"SQLite" not in content
    host, clock, local = Host(content), [1000.0], paths.APP_DB
    monkeypatch.setattr(live.requests, "head", host.head)
    monkeypatch.setattr(live.requests, "get", host.get)
    monkeypatch.setattr(live.time, "time", lambda: clock[0])
    monkeypatch.delenv(live.KEY, raising=False)
    refresh()
    assert paths.FAKE and not host.gets                          # 沒有金鑰就維持虛構房源
    monkeypatch.setenv(live.KEY, key.decode())
    refresh()
    first = paths.APP_DB
    assert not paths.FAKE and first != local and len(rows(first)) == 1 and paths.MODEL_FILE.read_bytes() == b"model"
    assert abs(first.stat().st_mtime - local.stat().st_mtime) < 2     # 顯示的是資料時間，不是下載時間
    refresh()
    clock[0] += live.CHECK + 1
    refresh()
    assert host.gets == 1                                        # 沒有新版就不重新下載
    host.version, clock[0] = "v2", clock[0] + live.CHECK + 1
    refresh()
    assert host.gets == 2 and paths.APP_DB != first and first.exists()   # 上一版先留著，給還在看的人
    host.broken, now, clock[0] = True, paths.APP_DB, clock[0] + live.CHECK + 1
    refresh()
    assert paths.APP_DB == now and not paths.FAKE


def test_wrong_key_keeps_the_invented_listings(source, monkeypatch, capsys):
    host = Host(live.pack(Fernet.generate_key())[0])
    monkeypatch.setattr(live.requests, "head", host.head)
    monkeypatch.setattr(live.requests, "get", host.get)
    monkeypatch.setenv(live.KEY, Fernet.generate_key().decode())
    live.refresh()
    assert paths.FAKE and "InvalidToken" in capsys.readouterr().out
    monkeypatch.setattr(live, "_state", {"next": 0.0, "version": None})
    monkeypatch.setenv(live.KEY, "不是金鑰")
    live.refresh()
    assert paths.FAKE


def test_wording_follows_the_data(monkeypatch):
    monkeypatch.setattr(paths, "DEMO", True)
    monkeypatch.setattr(paths, "FAKE", False)
    assert ui.e("591 欄位") == "591 欄位" and "並非 591 官方網站" in ui.footer("今天")
    monkeypatch.setattr(paths, "FAKE", True)
    assert ui.e("591 欄位") == "刊登欄位" and "虛構" in ui.footer("今天")
    monkeypatch.setattr(risk_ai, "dotenv_values", lambda *a: {"GEMINI_API_KEY": "本機"})
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    assert risk_ai.api_key() is None


def test_extra_stays_readable():
    text = json.dumps({"租金": "12000元", "特色": "洽林先生 0912345678"}, ensure_ascii=False)
    assert json.loads(live.scrub(text))["租金"] == "12000元"


def test_homes_confirmed_gone_are_left_out(source, monkeypatch):
    monkeypatch.setattr(live.alive, "gone", lambda: {1: "2026-12-27 01:00:00"})
    assert live.export(source / "out.db") == 0


@pytest.fixture
def ours(source, monkeypatch):
    """自動發布：假的上傳，記下傳了幾次。"""
    (source / ".env").write_text(f"{live.KEY}={Fernet.generate_key().decode()}\n", encoding="utf-8")
    monkeypatch.setattr(paths, "ROOT", source)
    monkeypatch.setattr(live, "RESULT", source / "live.json")
    sent = []
    monkeypatch.setattr(live, "upload", sent.append)
    return sent


def test_publish_uploads_and_remembers(ours):
    assert live.publish() and len(ours) == 1 and live.last()["count"] == 1 and "error" not in live.last()


def test_publish_keeps_the_old_version_when_something_is_wrong(ours, monkeypatch):
    live.note({"published": "昨天", "count": 100})
    assert not live.publish() and not ours                       # 房源突然少很多
    assert live.last()["published"] == "昨天" and live.last()["count"] == 100 and "掉到" in live.last()["error"]
    live.note({"count": 1})
    monkeypatch.setattr(live, "scrub", lambda s: s)
    assert not live.publish() and not ours and "沒有清掉" in live.last()["error"]


def test_publish_survives_a_failed_upload(ours, monkeypatch):
    def fail(content):
        raise OSError("斷線")
    monkeypatch.setattr(live, "upload", fail)
    assert not live.publish() and "斷線" in live.last()["error"]


def test_publish_without_a_key_does_nothing(ours, source):
    (source / ".env").write_text("", encoding="utf-8")
    assert not live.publish() and not ours


@pytest.mark.parametrize("fails,tries", [(0, 1), (1, 2), (9, 3)])
def test_upload_tries_again(monkeypatch, fails, tries):
    calls = []

    def gh(command, **more):
        if "upload" not in command:
            return SimpleNamespace(returncode=0)
        calls.append(command)
        return SimpleNamespace(returncode=int(len(calls) <= fails), stderr="x")
    monkeypatch.setattr(live.subprocess, "run", gh)
    monkeypatch.setattr(live.time, "sleep", lambda s: None)
    if fails == 9:
        with pytest.raises(SystemExit, match="上傳失敗"):
            live.upload(b"x")
    else:
        live.upload(b"x")
    assert len(calls) == tries


@pytest.mark.parametrize("demo,fake", [(False, False), (True, False), (True, True)])
def test_every_footer_links_to_the_about_page(monkeypatch, demo, fake):
    """三種頁尾分開寫，公開版的真實房源也要看得到關於和隱私權。"""
    monkeypatch.setattr(paths, "DEMO", demo)
    monkeypatch.setattr(paths, "FAKE", fake)
    html = ui.footer("今天")
    assert "?page=about#at-privacy" in html and "{" not in html


def test_training_report_travels_with_the_listings(source, monkeypatch):
    """模型在自己的電腦上重新訓練後，公開版的成績要跟著換。"""
    monkeypatch.setattr(paths, "REPORT_FILE", source / "report.json")
    (source / "report.json").write_text('{"採用模型": "XGBoost"}', encoding="utf-8")
    key = Fernet.generate_key()
    live.use(live.unpack(live.pack(key)[0], key, "with-report"))
    assert json.loads(paths.REPORT_FILE.read_text(encoding="utf-8")) == {"採用模型": "XGBoost", "清洗": {"全部": 3, "重複": 0, "商用": 1, "異常": 0}}
    paths.REPORT_FILE = source / "none.json"
    folder = live.unpack(live.pack(key)[0], key, "without")
    live.use(folder)
    assert not (folder / "report.json").exists() and paths.REPORT_FILE == source / "none.json"
