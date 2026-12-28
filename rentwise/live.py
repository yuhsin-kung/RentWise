"""公開版的真實房源。

    uv run python -m rentwise.live            # 打包並上傳現在的房源
    uv run python -m rentwise.live --check    # 只打包和檢查，不上傳

在這台電腦：從 app.db 挑出可以顯示的房源，清掉聯絡方式、姓氏和門牌號，連同模型壓縮加密，
放到 GitHub Release（標籤 live-data），每次覆蓋同一個檔案。
在公開網站：refresh() 用 Secrets 裡的 RENTWISE_DATA_KEY 解密；沒有金鑰或下載失敗就維持虛構房源。
"""

import argparse
import hashlib
import io
import json
import os
import re
import shutil
import sqlite3
import subprocess
import tempfile
import threading
import time
import zipfile
from contextlib import closing
from datetime import datetime
from pathlib import Path

import requests
from cryptography.fernet import Fernet, InvalidToken

from rentwise import alive, paths
from rentwise.crawl_591 import mask

TAG, NAME = "live-data", "live.bin"
URL = f"https://github.com/yuhsin-kung/RentWise/releases/download/{TAG}/{NAME}"
KEY = "RENTWISE_DATA_KEY"
FOLDER = paths.ROOT / "data" / "live"
CHECK, RETRY = 600, 300        # 多久看一次有沒有新資料；失敗時隔多久再試（秒）
GONE = "[聯絡方式已移除]"
RESULT = paths.ROOT / "data" / "live.json"
KEEP = .8                       # 比上次少兩成以上就不自動發布，多半是抓取或清洗出錯

# ---------- 清掉個人資料 ----------

SURNAMES = "王李張劉陳楊黃趙吳周徐孫馬朱胡郭何林高羅鄭梁謝宋唐許韓馮鄧曹彭曾蕭田董袁潘蔣蔡余杜葉程蘇魏呂丁任沈姚盧姜崔鍾譚陸汪范金石廖賈夏韋方白鄒孟熊秦邱江尹薛閻段雷侯龍史陶黎賀顧毛郝龔邵萬錢嚴武戴莫孔向湯溫康施洪柯翁莊顏游詹連古簡涂巫辛卓童藍紀歐官阮塗"
CONTACTS = [
    re.compile(r"https?://[!-~]+|(?:www\.|lin\.ee|line\.me)[!-~]*", re.I),
    re.compile(r"(?<!\d)[0０](?:\D{0,2}\d){8,9}(?!\d)"),                                       # 電話，數字間最多隔兩個字
    re.compile(r"(?<![\d.])\d{8,11}(?!\d)"),                                                  # 沒寫區碼的電話、LINE 用的號碼
    re.compile(r"[零〇一二三四五六七八九]{8,}"),
    re.compile(r"(?:電話|手機|專線|TEL|洽)\s*[:：]?\s*\d{3,4}[-\s]\d{3,4}(?:[-\s]\d{3,4})?", re.I),
    re.compile(r"(?:line|賴|微信|wechat|\bid)\s*(?:id|帳號)?\s*[:：]?\s*@?[a-z0-9_.\-@#]{4,}", re.I),
    re.compile(r"@[a-z0-9_.\-]{4,}", re.I),
]
PERSON = re.compile(rf"[{SURNAMES}][\u4e00-\u9fff]{{0,2}}?(小姐|先生|太太|女士)")
STAFF = re.compile(rf"(聯絡人|連絡人|專員|經紀人|經紀|營業員|仲介|房東|屋主)[ \t]*[:：][ \t]*[{SURNAMES}][\u4e00-\u9fff]{{1,2}}(?![\u4e00-\u9fff])")
HOUSE = re.compile(r"\d+(?:之\d+)?號.*$")


def scrub(text):
    """公開前再清一次。寧可多清，也不留聯絡方式。"""
    if not text or text != text:
        return None
    text = mask(str(text))
    for pattern in CONTACTS:
        text = pattern.sub(GONE, text)
    text = PERSON.sub(r"\1", text)
    text = STAFF.sub(r"\1", text)
    return re.sub(rf"{re.escape(GONE)}(?:\s*{re.escape(GONE)})+", GONE, text).strip()


def leftovers(text):
    """清完後還像聯絡方式的地方，正常應該是空的。"""
    return [m[0] for p in (*CONTACTS, PERSON, STAFF) for m in p.finditer(text or "")]


# ---------- 打包（在這台電腦） ----------

def export(target):
    """產生只含可公開內容的資料庫。回傳間數。"""
    import pandas as pd

    with closing(sqlite3.connect(f"file:{paths.APP_DB.as_posix()}?mode=ro", uri=True, timeout=60)) as db:
        homes = pd.read_sql("SELECT * FROM listings WHERE listed = 1 AND is_duplicate = 0 AND is_outlier = 0 AND is_commercial = 0", db)
        guesses = pd.read_sql("SELECT * FROM predictions", db)
        index = pd.read_sql("SELECT * FROM rent_index", db)
        have = {x[0] for x in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        extra = {name: pd.read_sql(f"SELECT * FROM {name}", db) for name in ("events", "pulse") if name in have}
    homes = alive.still_here(homes, alive.gone()).copy()          # 在自己的電腦上確認過已下架的也不放
    for column in ("title", "description", "extra"):
        homes[column] = homes[column].astype(object).map(scrub)
    homes["address"] = homes["address"].astype(object).map(lambda s: HOUSE.sub("", s) if isinstance(s, str) else None)
    bad = [x for column in ("title", "description", "extra") for s in homes[column].dropna() for x in leftovers(s)]
    if bad:
        raise SystemExit(f"還有 {len(bad)} 處像聯絡方式的內容沒有清掉，先不打包。")
    if homes["extra"].dropna().map(lambda s: not isinstance(json.loads(s), dict)).any():
        raise SystemExit("「更多資訊」清理後格式不對，先不打包。")
    with closing(sqlite3.connect(target)) as db, db:
        homes.to_sql("listings", db, index=False)
        guesses[guesses["id"].isin(homes["id"])].to_sql("predictions", db, index=False)
        index.to_sql("rent_index", db, index=False)
        for name, table in extra.items():       # 異動歷史只放看得到的房源；市場動態是各區每天的間數，沒有個別房源
            (table[table["id"].isin(homes["id"])] if "id" in table else table).to_sql(name, db, index=False)
        if "events" in extra:
            db.execute("CREATE INDEX events_of ON events (id)")
    return len(homes)


def pack(key):
    from rentwise import showcase

    try:            # 公開的房源檔沒有重複和異常的房源，清洗了幾間要先算好
        report = json.loads(paths.REPORT_FILE.read_text(encoding="utf-8")) | {"清洗": showcase.cleaning(paths.APP_DB)}
    except (OSError, ValueError):
        report = None
    with tempfile.TemporaryDirectory() as folder:
        database = Path(folder) / "app.db"
        count = export(database)
        updated = paths.APP_DB.stat().st_mtime
        out = io.BytesIO()
        with zipfile.ZipFile(out, "w", zipfile.ZIP_LZMA) as z:
            z.write(database, "app.db")
            z.write(paths.MODEL_FILE, "rent_model.joblib")
            if report:
                z.writestr("report.json", json.dumps(report, ensure_ascii=False))
            z.writestr("about.json", json.dumps({"updated": updated, "count": count}))
    return Fernet(key).encrypt(out.getvalue()), count


def upload(content):
    # 背景更新沒有視窗，不加這個設定會一直跳出黑色視窗
    gh = lambda *a: subprocess.run(["gh", *a], cwd=paths.ROOT, capture_output=True, text=True, encoding="utf-8", timeout=600, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    if gh("release", "view", TAG).returncode:
        made = gh("release", "create", TAG, "--title", "公開網站用的房源資料", "--notes", "已加密，只給公開網站讀取。", "--latest=false")
        if made.returncode:
            raise SystemExit(f"建立 Release 失敗：{made.stderr.strip()}")
    with tempfile.TemporaryDirectory() as folder:
        file = Path(folder) / NAME
        file.write_bytes(content)
        for wait in (10, 60, None):         # 覆蓋時會先刪掉舊檔，所以傳到一半斷線要馬上重試
            sent = gh("release", "upload", TAG, str(file), "--clobber")
            if not sent.returncode:
                return
            if wait:
                time.sleep(wait)
    raise SystemExit(f"上傳失敗：{sent.stderr.strip()}")


# ---------- 更新後自動發布（在這台電腦） ----------

def last():
    """上一次發布的結果。"""
    try:
        return json.loads(RESULT.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def publish():
    """清理、檢查、上傳。任何問題都不上傳，公開網站維持上一版；結果記在 data/live.json。回傳有沒有成功。"""
    from dotenv import dotenv_values

    now, before = f"{datetime.now():%Y-%m-%d %H:%M}", last()
    try:
        key = dotenv_values(paths.ROOT / ".env").get(KEY)
        if not key:
            raise SystemExit(f".env 沒有 {KEY}，先手動執行一次 python -m rentwise.live。")
        content, count = pack(key)
        if count < before.get("count", 0) * KEEP:
            raise SystemExit(f"房源從 {before['count']:,} 間掉到 {count:,} 間，可能是資料有問題，先不發布。確認沒錯再手動執行 python -m rentwise.live。")
        upload(content)
    except (Exception, SystemExit) as e:
        note(before | {"failed": now, "error": f"{type(e).__name__}：{e}"})
        print(f"公開版沒有更新，維持上一版：{e}", flush=True)
        return False
    note({"published": now, "count": count})
    print(f"公開版已更新：{count:,} 間", flush=True)
    return True


def note(result):
    RESULT.write_text(json.dumps(result, ensure_ascii=False), encoding="utf-8")


# ---------- 下載（在公開網站） ----------

_lock, _state = threading.Lock(), {"next": 0.0, "version": None}


def use(folder):
    paths.APP_DB, paths.MODEL_FILE, paths.FAKE = folder / "app.db", folder / "rent_model.joblib", False
    if (folder / "report.json").exists():       # 舊的房源檔沒有附，就用程式碼裡的那一份
        paths.REPORT_FILE = folder / "report.json"


def unpack(content, key, version):
    """解密後放進以版本命名的資料夾，正在看舊資料的人不受影響。"""
    folder = FOLDER / hashlib.sha256(version.encode()).hexdigest()[:16]
    if not (folder / "about.json").exists():
        with zipfile.ZipFile(io.BytesIO(Fernet(key).decrypt(content))) as z:
            folder.mkdir(parents=True, exist_ok=True)
            for name in ("app.db", "rent_model.joblib", *(["report.json"] if "report.json" in z.namelist() else []), "about.json"):       # about.json 最後寫，代表已完成
                (folder / name).write_bytes(z.read(name))
        updated = json.loads((folder / "about.json").read_text(encoding="utf-8"))["updated"]
        os.utime(folder / "app.db", (updated, updated))
    return folder


def refresh():
    """有新資料就換上。第一次要等；之後在背景下載、整理好才換，正在看的人不用等。"""
    if not os.environ.get(KEY) or time.time() < _state["next"]:
        return None
    if _state["version"] is None:
        return renew()
    if _lock.locked():          # 已經在換了
        return None
    work = threading.Thread(target=renew, daemon=True)
    work.start()
    return work


def renew():
    """下載並換上新資料。任何問題都維持目前的資料，不讓網站壞掉。"""
    from rentwise import store

    key = os.environ.get(KEY)
    with _lock:
        if time.time() < _state["next"]:
            return
        _state["next"] = time.time() + RETRY
        try:
            head = requests.head(URL, allow_redirects=True, timeout=10)
            head.raise_for_status()
            version = head.headers.get("ETag") or head.headers.get("Last-Modified") or ""
            if version != _state["version"] or not version:
                reply = requests.get(URL, timeout=60)
                reply.raise_for_status()
                folder = unpack(reply.content, key, version)
                old = [x for x in FOLDER.iterdir() if x not in (folder, paths.APP_DB.parent)]
                if _state["version"] is not None:
                    store.ready(folder / "app.db")       # 整理兩萬間要一陣子，做完才換
                use(folder)
                _state["version"] = version
                for x in old:
                    shutil.rmtree(x, ignore_errors=True)
            _state["next"] = time.time() + CHECK
        except (requests.RequestException, InvalidToken, ValueError, KeyError, OSError, zipfile.BadZipFile) as e:
            print(f"真實房源沒有更新：{type(e).__name__}")      # 只寫種類，不寫內容


def main():
    from dotenv import dotenv_values, set_key

    parser = argparse.ArgumentParser(description="打包並上傳公開網站用的真實房源")
    parser.add_argument("--check", action="store_true", help="只打包和檢查，不上傳")
    args = parser.parse_args()
    env = paths.ROOT / ".env"
    key = dotenv_values(env).get(KEY)
    if not key:
        key = Fernet.generate_key().decode()
        set_key(env, KEY, key)
        print(f"已產生加密金鑰，存在 .env 的 {KEY}。")
    content, count = pack(key)
    print(f"{count:,} 間，{len(content) / 1e6:.1f} MB，資料時間 {datetime.fromtimestamp(paths.APP_DB.stat().st_mtime):%Y-%m-%d %H:%M}")
    if not args.check:
        upload(content)
        note({"published": f"{datetime.now():%Y-%m-%d %H:%M}", "count": count})
        print("已上傳，公開網站 10 分鐘內會換上。")


if __name__ == "__main__":
    main()
