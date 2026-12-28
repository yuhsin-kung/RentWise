"""RentWise 591 租屋爬蟲（台北市 + 新北市）

資料來源：591 租屋網，經授權使用。

用法：
    python crawl_591.py                 蒐集房源清單 + 詳細資料（可隨時 Ctrl+C，再執行會接續）
    python crawl_591.py --limit 20      只抓 20 筆詳細資料（測試用）
    python crawl_591.py --only 士林區 北投區   只抓指定行政區
    python crawl_591.py --refresh       重新掃描清單，加入新刊登的房源
    python crawl_591.py --loop          一直抓到全部抓完，每小時順便看一次新房源（雙擊 run_crawler.bat）
    python crawl_591.py --auto          背景更新：新房源優先，每天掃一次完整清單找出下架的（見 update.py）
    python crawl_591.py --status        看目前進度
    python crawl_591.py --export        匯出 CSV（Excel 可直接開）

流程分兩段：先掃列表頁收集房源編號，再逐一讀取詳細頁。
進度都存在 rentwise.db，每一頁處理完就存檔，中斷不會遺失。
不儲存房東或仲介的姓名、電話、LINE；描述文字中的聯絡方式會先遮掉。
"""

import argparse
import csv
import ctypes
import json
import math
import random
import re
import sqlite3
import sys
import time
import unicodedata
from datetime import datetime, timedelta
from pathlib import Path

import requests
from bs4 import BeautifulSoup

HERE = Path(__file__).resolve().parent
DB_PATH = HERE / "rentwise.db"
CSV_PATH = HERE / "listings.csv"
BASE = "https://rent.591.com.tw"
PAGE_SIZE = 30

KINDS = {1: "整層住家", 2: "獨立套房", 3: "分租套房", 4: "雅房"}

SECTIONS = {
    ("台北市", 1): {
        1: "中正區", 2: "大同區", 3: "中山區", 4: "松山區", 5: "大安區", 6: "萬華區",
        7: "信義區", 8: "士林區", 9: "北投區", 10: "內湖區", 11: "南港區", 12: "文山區",
    },
    ("新北市", 3): {
        20: "萬里區", 21: "金山區", 26: "板橋區", 27: "汐止區", 28: "深坑區", 29: "石碇區",
        30: "瑞芳區", 31: "平溪區", 32: "雙溪區", 33: "貢寮區", 34: "新店區", 35: "坪林區",
        36: "烏來區", 37: "永和區", 38: "中和區", 39: "土城區", 40: "三峽區", 41: "樹林區",
        42: "鶯歌區", 43: "三重區", 44: "新莊區", 45: "泰山區", 46: "林口區", 47: "蘆洲區",
        48: "五股區", 49: "八里區", 50: "淡水區", 51: "三芝區", 52: "石門區",
    },
}

# 東吳周邊先抓；其餘打散，這樣中途停下來資料也不會偏向某一區
PRIORITY = ("士林區", "北投區", "中山區")

COLUMNS = {
    "id": "INTEGER PRIMARY KEY", "status": "TEXT DEFAULT 'pending'", "tries": "INTEGER DEFAULT 0",
    "city": "TEXT", "district": "TEXT", "kind": "TEXT", "title": "TEXT", "url": "TEXT",
    "address": "TEXT", "road": "TEXT", "lat": "REAL", "lng": "REAL",
    "rent": "INTEGER", "price_per_ping": "REAL", "deposit": "TEXT", "management_fee": "TEXT",
    "water_fee": "TEXT", "electric_fee": "TEXT", "service_fee": "TEXT", "rent_includes": "TEXT",
    "ping": "REAL", "layout": "TEXT", "floor": "TEXT", "total_floor": "INTEGER",
    "building_type": "TEXT", "age": "TEXT", "elevator": "TEXT", "balcony": "TEXT",
    "cooking": "TEXT", "pets": "TEXT", "min_lease": "TEXT", "move_in": "TEXT",
    "metro": "TEXT", "metro_distance_m": "INTEGER",
    "tags": "TEXT", "equipment": "TEXT", "equipment_missing": "TEXT",
    "description": "TEXT", "images": "TEXT", "poster_type": "TEXT", "extra": "TEXT",
    "posted_at": "TEXT", "updated_at": "TEXT", "found_at": "TEXT", "crawled_at": "TEXT",
    # 更新狀態：listed=0 是「可能已下架」；資料仍保留，可用來訓練
    "last_seen_at": "TEXT", "missed": "INTEGER DEFAULT 0", "listed": "INTEGER DEFAULT 1", "gone_at": "TEXT",
    "priority": "INTEGER DEFAULT 0", "recheck": "INTEGER DEFAULT 0", "list_rent": "INTEGER",
    "previous_rent": "INTEGER", "price_changed_at": "TEXT", "asked_at": "TEXT",      # asked_at：上次專程去核對還在不在
}
INTERNAL = ("status", "tries", "missed", "priority", "recheck", "list_rent", "asked_at")   # 不匯出
SWEEP_HOURS = 20       # 距離上次完整掃描超過這麼久，就再掃一次
MISSED_LIMIT = 2       # 連續幾次完整掃描都沒出現，才算可能已下架
ASLEEP_AFTER = 300     # 秒；比最長的重試等待（160 秒）還久
ASK_MOST = 200         # 每輪最多核對幾間清單上消失的房源；一間約 3.4 秒，200 間約 11 分鐘
TERMS = {"deposit": "押金", "management_fee": "管理費", "min_lease": "最短租期", "cooking": "開伙", "pets": "寵物"}      # 這些有改就記成「出租條件有變」
REST_HOURS = 6         # 被網站限制後，自動更新先休息這麼久


class Blocked(Exception):
    """網站拒絕或限制存取：停下來，不嘗試繞過。"""


class TimeUp(Exception):
    """這次的時間用完了，進度已存好，下次接續。"""


def stamp(moment=None):
    return (moment or datetime.now()).strftime("%Y-%m-%d %H:%M:%S")


# ---------- 資料庫 ----------

def open_db(path=DB_PATH):
    db = sqlite3.connect(path)
    db.row_factory = sqlite3.Row
    db.execute("CREATE TABLE IF NOT EXISTS listings (%s)" % ", ".join(f"{k} {v}" for k, v in COLUMNS.items()))
    db.execute("""CREATE TABLE IF NOT EXISTS scans (
        section INTEGER, kind INTEGER, next_page INTEGER, pages INTEGER, total INTEGER,
        done INTEGER DEFAULT 0, PRIMARY KEY (section, kind))""")
    db.execute("CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT)")
    have = {r["name"] for r in db.execute("PRAGMA table_info(listings)")}
    for name, kind in COLUMNS.items():       # 舊資料庫補上新欄位
        if name not in have:
            db.execute(f"ALTER TABLE listings ADD COLUMN {name} {kind}")
    db.execute("UPDATE listings SET last_seen_at=found_at WHERE last_seen_at IS NULL")
    db.execute("CREATE TABLE IF NOT EXISTS events (at TEXT, id INTEGER, event TEXT, rent INTEGER, old_rent INTEGER, note TEXT)")
    db.execute("CREATE INDEX IF NOT EXISTS events_id ON events (id)")
    if not get_meta(db, "events_started"):       # 以前沒有逐次記錄，先用現有欄位補上知道的
        db.execute("INSERT INTO events SELECT found_at, id, 'new', COALESCE(previous_rent, rent, list_rent), NULL, NULL FROM listings WHERE found_at IS NOT NULL")
        db.execute("INSERT INTO events SELECT price_changed_at, id, 'price', rent, previous_rent, NULL FROM listings WHERE price_changed_at IS NOT NULL AND previous_rent IS NOT NULL AND rent != previous_rent")
        db.execute("INSERT INTO events SELECT gone_at, id, 'gone', rent, NULL, NULL FROM listings WHERE listed=0 AND gone_at IS NOT NULL")
        set_meta(db, "events_started", stamp())
    db.commit()
    return db


def log(db, listing_id, event, rent=None, old_rent=None, note=None):
    """房源異動歷史，只加不改。event：new 首次看到、price 改價、gone 下架、back 重新上架、terms 出租條件有變。"""
    db.execute("INSERT INTO events VALUES (?,?,?,?,?,?)", (stamp(), listing_id, event, rent, old_rent, note))


def get_meta(db, key):
    row = db.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
    return row["value"] if row else None


def set_meta(db, key, value):
    db.execute("INSERT OR REPLACE INTO meta VALUES (?,?)", (key, value))


def hours_since(text):
    return (datetime.now() - datetime.fromisoformat(text)).total_seconds() / 3600 if text else float("inf")


class OnlyOne:
    """同時只能有一個爬蟲，避免對網站加倍送出要求。程式結束或當掉時，系統會自動釋放。"""

    def __init__(self, path):
        self.file = open(path, "a+b")

    def acquire(self):
        try:
            self.file.seek(0)
            if sys.platform == "win32":
                import msvcrt
                msvcrt.locking(self.file.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(self.file, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return True
        except OSError:
            return False

    def close(self):
        self.file.close()


# ---------- 連線 ----------

class Client:
    def __init__(self, delay, minutes=None):
        self.delay = delay
        self.checked = time.monotonic()
        self.deadline = self.checked + minutes * 60 if minutes else None
        self.last = 0.0
        self.session = requests.Session()
        self.session.headers.update({
            "User-Agent": "Mozilla/5.0 (compatible; RentWise-student-research/1.0)",
            "Accept-Language": "zh-TW,zh;q=0.9",
        })

    def get(self, url, params=None):
        """回傳 HTML；房源已下架回傳 None。"""
        problem = ""
        for attempt in range(4):
            if self.deadline:
                now = time.monotonic()
                # 兩次檢查隔了好幾分鐘，代表電腦睡著過；睡眠不算在抓取時間裡
                if now - self.checked > ASLEEP_AFTER:
                    self.deadline += now - self.checked
                self.checked = now
                if now > self.deadline:
                    raise TimeUp
            wait = self.last + self.delay * random.uniform(0.9, 1.3) - time.monotonic()
            if wait > 0:
                time.sleep(wait)
            try:
                r = self.session.get(url, params=params, timeout=30)
                self.last = time.monotonic()
            except requests.RequestException as e:
                self.last = time.monotonic()
                problem = type(e).__name__
            else:
                if r.status_code == 200:
                    r.encoding = "utf-8"
                    return r.text
                if r.status_code in (404, 410):
                    return None
                problem = f"HTTP {r.status_code}"
                if r.status_code in (401, 403):
                    raise Blocked(problem)
            pause = 20 * 2 ** attempt
            print(f"\n  {problem}，{pause} 秒後重試…", flush=True)
            time.sleep(pause)
        raise Blocked(f"連續失敗：{problem}")


# ---------- 解析工具 ----------

def text_of(node):
    return re.sub(r"\s+", " ", node.get_text(" ", strip=True)).strip() if node else ""


def number(s):
    m = re.search(r"\d[\d,]*(?:\.\d+)?", s or "")
    return float(m.group().replace(",", "")) if m else None


CONTACT_LINE = re.compile(
    r"聯[絡繫系]|來電|電話|手機|專線|洽詢|\bLINE\b|賴\s*[:：]|微信|wechat|"
    r"經紀人|營業員|登字第|房仲|(?:先生|小姐|太太)\s*[:：]?\s*0\d", re.I)
PHONE = re.compile(r"(?<!\d)(?:\+?886[-\s]?|0)(?:\d[-\s.]*){8,9}(?!\d)")
EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+")
HANDLE = re.compile(r"(?:line|id|賴)\s*(?:id)?\s*[:：]?\s*@?[a-z0-9_.\-]{4,}", re.I)


def clean_description(node):
    """保留描述原文，移除聯絡方式。"""
    if not node:
        return ""
    raw = unicodedata.normalize("NFKC", node.get_text("\n", strip=True))
    raw = raw.replace("\ufe0f", "").replace("\u20e3", "")
    lines = []
    for line in raw.split("\n"):
        line = line.strip()
        if not line:
            continue
        # 短的聯絡資訊整行拿掉；長句可能含有房屋資訊，只遮掉號碼
        if CONTACT_LINE.search(line) and len(line) <= 40:
            continue
        lines.append(mask(line))
    return "\n".join(lines)


JS_TOKEN = re.compile(r'"(?:[^"\\]|\\.)*"|void 0|[\[\]{}(),]|[^\s,\[\]{}()"]+')


def nuxt_position(html):
    """從頁面內嵌資料取出房源座標。內嵌資料是 function(a,b,…){…}(值,值,…) 的壓縮格式。"""
    head = re.search(r"window\.__NUXT__=\(function\(([^)]*)\)\{", html)
    spot = re.search(r"positionRound:\{.{0,400}?\blat:([^,}]+),lng:([^,}]+)", html, re.S)
    if not head or not spot:
        return None, None
    end = html.find("</script>", head.end())
    start = html.rfind("}(", head.end(), end)
    if start < 0:
        return None, None
    values, depth, current = [], 0, []
    for token in JS_TOKEN.findall(html[start + 2:end]):
        if token in "([{":
            depth += 1
        elif token in ")]}":
            if depth == 0:
                break
            depth -= 1
        elif token == "," and depth == 0:
            values.append("".join(current))
            current = []
            continue
        current.append(token)
    values.append("".join(current))
    table = dict(zip(head.group(1).split(","), values))

    def resolve(name):
        value = table.get(name.strip(), name).strip().strip('"')
        try:
            return float(value)
        except ValueError:
            return None

    lat, lng = resolve(spot.group(1)), resolve(spot.group(2))
    # 雙北範圍外的座標視為錯誤
    if lat and lng and 24.6 < lat < 25.4 and 121.2 < lng < 122.1:
        return lat, lng
    return None, None


def mask(s):
    for pattern in (EMAIL, PHONE, HANDLE):
        s = pattern.sub("[聯絡方式已移除]", s)
    return s


def clean_title(s):
    return mask(unicodedata.normalize("NFKC", s or "")).strip()


def to_date(s, now):
    """把「12月3日」「2天前」「3小時內」換成日期；看不懂就回傳 None。"""
    m = re.search(r"(?:(\d{4})年)?(\d{1,2})月(\d{1,2})日", s)
    if m:
        year = int(m.group(1) or now.year)
        if not m.group(1) and (int(m.group(2)), int(m.group(3))) > (now.month, now.day):
            year -= 1
        return f"{year}-{int(m.group(2)):02d}-{int(m.group(3)):02d}"
    for word, days in (("今", 0), ("剛剛", 0), ("昨", 1), ("前天", 2)):
        if word in s:
            return (now - timedelta(days=days)).strftime("%Y-%m-%d")
    m = re.search(r"(\d+)\s*(分鐘|小時|天|個月)(?:前|內)", s)
    if not m:
        return None
    n = int(m.group(1))
    delta = {"分鐘": timedelta(minutes=n), "小時": timedelta(hours=n),
             "天": timedelta(days=n), "個月": timedelta(days=30 * n)}[m.group(2)]
    return (now - delta).strftime("%Y-%m-%d")


def parse_list(html):
    soup = BeautifulSoup(html, "html.parser")
    items = []
    for node in soup.select(".item[data-id]"):
        link = node.select_one("a.link")
        if link and node["data-id"].isdigit():
            items.append((int(node["data-id"]), clean_title(link.get("title") or text_of(link)), text_of(node)))
    m = re.search(r"找到\s*([\d,]+)\s*間", soup.get_text(" ", strip=True))
    return items, int(m.group(1).replace(",", "")) if m else None


def list_facts(body):
    """從列表的一格文字取出行政區、房型、租金、幾分鐘前更新。看不懂的為 None。"""
    district = re.search(r"(?<!\S)(\S{2}區)-", body)
    kind = next((k for k in KINDS.values() if re.search(rf"(?<!\S){k}(?!\S)", body)), None)
    rent = re.search(r"([\d,]{4,})\s*元/月", body)
    age = None
    if m := re.search(r"(\d+)\s*(分鐘|小時|天|個月)(?:內|前)更新", body):
        age = int(m.group(1)) * {"分鐘": 1, "小時": 60, "天": 1440, "個月": 43200}[m.group(2)]
    elif re.search(r"剛剛更新", body):
        age = 0
    elif re.search(r"昨日更新", body):
        age = 1440
    return {"district": district and district.group(1), "kind": kind, "age": age,
            "rent": int(rent.group(1).replace(",", "")) if rent else None}


PHOTO = re.compile(r"https://img\d\.591\.com\.tw/house/[^\"'\s!\\]+?\.(?:jpe?g|png|webp)", re.I)


def one_each(urls):
    """同一張照片會同時放在 img1 和 img2 兩台主機，只留一張。"""
    first = {}
    for x in urls:
        first.setdefault(re.sub(r"^https://img\d\.", "", x), x)
    return list(first.values())


def parse_detail(html, listing_id):
    soup = BeautifulSoup(html, "html.parser")
    price = soup.select_one(".house-price")
    if not price:
        return None
    now = datetime.now()
    row = {"title": clean_title(text_of(soup.select_one("h1"))), "url": f"{BASE}/{listing_id}"}

    row["rent"] = number(text_of(price.select_one("strong")))
    m = re.search(r"押金\s*([^\s]+)", text_of(price))
    row["deposit"] = m.group(1) if m else None
    m = re.search(r"租金含\s*([^\s]+)", text_of(price))
    row["rent_includes"] = m.group(1) if m else None

    for part in (text_of(x) for x in soup.select(".pattern > span:not(.line)")):
        if re.fullmatch(r"[\d.]+\s*坪", part):
            row["ping"] = number(part)
        elif re.search(r"\d+房|開放", part):
            row["layout"] = part
        elif "/" in part and "F" in part.upper():
            floor, total = part.split("/", 1)
            row["floor"] = floor.strip()
            row["total_floor"] = number(total)
        elif part in ("公寓", "電梯大樓", "透天厝", "別墅"):
            row["building_type"] = part

    address = text_of(soup.select_one(".address .load-map"))
    row["address"] = address or None
    m = re.match(r"(.{1,3}?區)(.*)", address)
    if m:
        row["district"], row["road"] = m.group(1), m.group(2) or None
    row["lat"], row["lng"] = nuxt_position(html)

    subway = soup.select_one(".traffic .icon-subway")
    if subway:
        row["metro"] = text_of(subway.select_one("b")) or None
        row["metro_distance_m"] = number(text_of(subway.select_one("strong")))

    # 所有「欄位：值」原樣保留在 extra，之後要補欄位不必重爬
    extra = {}
    for node in soup.select(".service .desc-item"):
        extra[text_of(node.select_one(".desc-label"))] = text_of(node.select_one(".desc-value"))
    for node in soup.select("section.house-detail .item"):
        extra[text_of(node.select_one(".label"))] = text_of(node.select_one(".value"))
    extra.pop("", None)
    for column, label in {
        "management_fee": "管理費", "water_fee": "水費", "electric_fee": "電費", "service_fee": "服務費",
        "age": "屋齡", "elevator": "電梯", "balcony": "陽台", "cooking": "開伙", "pets": "養寵物",
        "min_lease": "最短租期", "move_in": "可遷入日",
    }.items():
        value = extra.get(label)
        row[column] = value if value not in (None, "", "-", "未提供") else None
    row["extra"] = json.dumps(extra, ensure_ascii=False)

    have, missing = [], []
    for node in soup.select(".service .facility dl"):
        name = text_of(node.select_one("dd"))
        if name:
            (missing if "del" in (node.get("class") or []) else have).append(name)
    row["equipment"] = "、".join(have) or None
    row["equipment_missing"] = "、".join(missing) or None
    row["tags"] = "、".join(text_of(x) for x in soup.select(".house-label .label-item")) or None

    row["description"] = clean_description(soup.select_one(".house-condition-content .article")) or None
    m = re.match(r"(屋主|仲介|代理人|房東)", text_of(soup.select_one(".contact-info .name")))
    row["poster_type"] = m.group(1) if m else None

    row["images"] = json.dumps(one_each(PHOTO.findall(html.replace("\\u002F", "/")))[:10])

    m = re.search(r"此房屋在\s*(.+?)\s*發佈\s*(?:[(（](.*?)[)）])?", soup.get_text(" ", strip=True))
    if m:
        row["posted_at"] = to_date(m.group(1), now)
        row["updated_at"] = to_date(m.group(2) or "", now)

    if row["rent"] and row.get("ping"):
        row["price_per_ping"] = round(row["rent"] / row["ping"], 1)
    row["crawled_at"] = now.strftime("%Y-%m-%d %H:%M:%S")
    return row


# ---------- 兩個階段 ----------

def saw(db, listing_id, city, district, kind, title, rent, priority=1):
    """在清單上看到一間房源：新的加入待抓，已知的記下仍在架上；改價或重新上架的排進優先重抓。回傳是否為新房源。"""
    now = stamp()
    old = db.execute("SELECT status, rent, list_rent, listed FROM listings WHERE id=?", (listing_id,)).fetchone()
    if old is None:
        db.execute("INSERT INTO listings (id, city, district, kind, title, url, found_at, last_seen_at, list_rent, priority) "
                   "VALUES (?,?,?,?,?,?,?,?,?,?)",
                   (listing_id, city, district, kind, title, f"{BASE}/{listing_id}", now, now, rent, priority))
        log(db, listing_id, "new", rent)
        return True
    if not old["listed"]:
        log(db, listing_id, "back", rent)
    db.execute("UPDATE listings SET last_seen_at=?, missed=0, listed=1, gone_at=NULL, list_rent=COALESCE(?, list_rent) WHERE id=?",
               (now, rent, listing_id))
    if old["status"] == "gone":
        db.execute("UPDATE listings SET status='pending', tries=0, priority=1 WHERE id=?", (listing_id,))
    # 和「上次列表價」比，避免列表與詳細頁寫法不同時每次都重抓
    before = old["list_rent"] if old["list_rent"] is not None else old["rent"]
    if old["status"] == "done" and rent and before and rent != before:
        db.execute("UPDATE listings SET recheck=1, priority=1, tries=0 WHERE id=?", (listing_id,))
    return False


def scan_new(db, client, max_pages=40):
    """只看最近更新的房源：依更新時間由新到舊翻頁，翻到上次看過的時間點就停。"""
    for city, region in SECTIONS:
        started, key = datetime.now(), f"new_scan_{region}"
        window = min(hours_since(get_meta(db, key)), 24) * 60 + 15      # 分鐘；多看一點避免漏掉
        found = 0
        for page in range(1, max_pages + 1):
            items, _ = parse_list(client.get(f"{BASE}/list", {"region": region, "sort": "posttime_desc", "page": page}) or "")
            if not items:
                print(f"[最新] {city} 第 {page} 頁沒有內容，下次再補", flush=True)
                break
            facts = [list_facts(body) for *_, body in items]
            for (listing_id, title, _), f in zip(items, facts):
                if f["district"] in SECTIONS[city, region].values() and f["kind"]:
                    found += saw(db, listing_id, city, f["district"], f["kind"], title, f["rent"])
            db.commit()
            ages = [f["age"] for f in facts if f["age"] is not None]
            if ages and min(ages) > window:
                break
        if items:
            set_meta(db, key, stamp(started))
            db.commit()
        print(f"[最新] {city} 看了 {page} 頁，新房源 {found} 間", flush=True)


def start_sweep(db):
    """開始新一輪完整掃描；上一輪沒掃完就接續，不重來。"""
    unfinished = get_meta(db, "sweep_started") and not get_meta(db, "sweep_finished")
    if not unfinished:
        db.execute("DELETE FROM scans")
        set_meta(db, "sweep_started", stamp())
        db.execute("DELETE FROM meta WHERE key='sweep_finished'")
        db.commit()


def finish_sweep(db):
    """完整掃完才結算：這一輪沒出現的記一次，連續 MISSED_LIMIT 次才標為可能已下架。"""
    started = get_meta(db, "sweep_started")
    jobs = sum(map(len, SECTIONS.values())) * len(KINDS)
    done, expected = db.execute("SELECT COUNT(*), SUM(total) FROM scans WHERE done=1").fetchone()
    if not started or get_meta(db, "sweep_finished") or done < jobs:
        return None
    seen = db.execute("SELECT COUNT(*) FROM listings WHERE last_seen_at>=?", (started,)).fetchone()[0]
    set_meta(db, "sweep_finished", stamp())
    if not expected or seen < expected * .9:
        db.commit()
        print(f"[下架] 清單應有 {expected or 0:,} 間，只看到 {seen:,} 間，可能是網頁有問題，這次不判斷下架", flush=True)
        return None
    db.execute("UPDATE listings SET missed=missed+1 WHERE listed=1 AND last_seen_at<?", (started,))
    db.execute("INSERT INTO events SELECT ?, id, 'gone', rent, NULL, NULL FROM listings WHERE listed=1 AND missed>=?", (stamp(), MISSED_LIMIT))
    gone = db.execute("UPDATE listings SET listed=0, gone_at=? WHERE listed=1 AND missed>=?", (stamp(), MISSED_LIMIT)).rowcount
    db.execute("UPDATE listings SET status='gone' WHERE listed=0 AND status='pending'")
    db.commit()
    print(f"[下架] 完整掃描完成，{gone:,} 間可能已下架", flush=True)
    return gone


def scan_lists(db, client, only):
    """第一階段：依「行政區 × 房型」掃列表頁，收集房源編號。"""
    jobs = [(city, region, sid, name, kid, kname)
            for (city, region), sections in SECTIONS.items()
            for sid, name in sections.items() if not only or name in only
            for kid, kname in KINDS.items()]
    for n, (city, region, sid, name, kid, kname) in enumerate(jobs, 1):
        scan = db.execute("SELECT * FROM scans WHERE section=? AND kind=?", (sid, kid)).fetchone()
        if scan and scan["done"]:
            continue
        page = scan["next_page"] if scan else 1
        pages = scan["pages"] if scan else 1
        total = scan["total"] if scan else 0
        while page <= pages:
            html = client.get(f"{BASE}/list", {"region": region, "section": sid, "kind": kid, "page": page})
            items, found = parse_list(html or "")
            if page == 1:
                total = found or 0
                pages = max(1, math.ceil(total / PAGE_SIZE))
            new = 0
            for listing_id, title, body in items if total else []:
                # 列表會混入推薦的其他物件，只收符合這一區、這一房型的
                if name in body and kname in body:
                    new += saw(db, listing_id, city, name, kname, title, list_facts(body)["rent"],
                               priority=0)      # 掃清單補到的不是剛上架的，不插隊
            page += 1
            db.execute("INSERT OR REPLACE INTO scans VALUES (?,?,?,?,?,?)",
                       (sid, kid, page, pages, total, int(page > pages)))
            db.commit()
            print(f"[清單 {n}/{len(jobs)}] {city}{name} {kname} 第 {page - 1}/{pages} 頁，新增 {new} 筆", flush=True)


def crawl_details(db, client, limit, only, fresh=False, missing=False):
    """第二階段：逐一讀取詳細頁。新房源與改價的優先；fresh=True 時只處理這些。

    missing=True：只核對清單上消失的。還在就恢復正常，確定不在就下架，看不出來的保留原狀，下次排到後面再問。
    """
    where, args = "(status='pending' OR recheck=1)" + (" AND priority=1" if fresh else ""), []
    if missing:
        where = "status='done' AND listed=1 AND missed>=1"
    if only:
        where += " AND district IN (%s)" % ",".join("?" * len(only))
        args += only
    ids = db.execute(f"SELECT id, district, status, priority, rent, last_seen_at, listed, asked_at, {', '.join(TERMS)} FROM listings WHERE {where}", args).fetchall()
    order = random.Random(591)
    # 最近一次掃清單沒看到的多半已下架，排最後
    swept = get_meta(db, "sweep_started") or ""
    queue = sorted(ids, key=lambda r: (-r["priority"], -r["id"] if r["priority"] else 0, (r["last_seen_at"] or "") < swept,
                                       r["district"] not in PRIORITY, order.random()))[:limit]
    if missing:         # 沒問過的先問，其中最近還看過的優先
        queue = sorted(sorted(ids, key=lambda r: r["last_seen_at"] or "", reverse=True), key=lambda r: r["asked_at"] or "")[:limit]
    total = len(ids) if missing else db.execute("SELECT COUNT(*) FROM listings WHERE status='pending' OR recheck=1").fetchone()[0]
    label = "核對" if missing else "新房源" if fresh else "詳細"
    started, bad_in_a_row = time.monotonic(), 0
    for n, item in enumerate(queue, 1):
        html = client.get(f"{BASE}/{item['id']}")
        row = parse_detail(html, item["id"]) if html else None
        if html and not row and "物件不存在" in html:
            html = None
        if row:
            bad_in_a_row = 0
            row.update(status="done", recheck=0, priority=0, tries=0, missed=0, last_seen_at=stamp(), asked_at=stamp())
            if item["status"] == "done" and item["rent"] and row["rent"] and row["rent"] != item["rent"]:
                row.update(previous_rent=item["rent"], price_changed_at=row["crawled_at"])
                log(db, item["id"], "price", row["rent"], item["rent"])
            if item["status"] == "done" and (other := [name for key, name in TERMS.items() if item[key] and row.get(key) and item[key] != row[key]]):
                log(db, item["id"], "terms", row["rent"], note="、".join(other))
            if not item["listed"]:
                log(db, item["id"], "back", row["rent"])
                db.execute("UPDATE listings SET listed=1, gone_at=NULL WHERE id=?", (item["id"],))
            # 詳細頁沒有的值不要蓋掉清單階段已知的行政區與標題
            row = {k: v for k, v in row.items() if v is not None}
            db.execute("UPDATE listings SET %s WHERE id=?" % ", ".join(f"{k}=?" for k in row),
                       (*row.values(), item["id"]))
            note = f"{row.get('district', '')} {row.get('rent', 0):,.0f} 元 {row.get('title', '')[:24]}"
        elif html is None:
            if item["listed"]:
                log(db, item["id"], "gone", item["rent"])
            # 抓過的保留資料，只標記下架；沒抓過的沒有內容可留
            db.execute("UPDATE listings SET status=?, listed=0, gone_at=?, recheck=0, priority=0 WHERE id=?",
                       ("done" if item["status"] == "done" else "gone", stamp(), item["id"]))
            note = "已下架"
        else:
            bad_in_a_row += 1
            db.execute("UPDATE listings SET tries=tries+1, asked_at=?, "
                       "recheck=CASE WHEN tries>=2 THEN 0 ELSE recheck END, "
                       "status=CASE WHEN status='done' THEN 'done' WHEN tries>=2 THEN 'error' ELSE 'pending' END WHERE id=?",
                       (stamp(), item["id"]))
            note = "讀不到房源內容，稍後再試"
        db.commit()
        if bad_in_a_row >= 10:
            raise Blocked("連續 10 頁讀不到房源內容，可能是網頁改版或被限制")
        left = max(total - n, 0)
        hours = (time.monotonic() - started) / n * left / 3600
        print(f"[{label} {n}/{len(queue)}] 全部還剩 {left:,} 間，約 {hours:.1f} 小時｜{note}", flush=True)


# ---------- 其他指令 ----------

def show_status(db):
    rows = db.execute("SELECT status, COUNT(*) c FROM listings GROUP BY status").fetchall()
    names = {"pending": "待抓取", "done": "已完成", "gone": "已下架", "error": "讀取失敗"}
    print("、".join(f"{names[r['status']]} {r['c']:,}" for r in rows) or "還沒有資料")
    for r in db.execute("SELECT city, district, COUNT(*) c, SUM(status='done') d FROM listings "
                        "GROUP BY city, district ORDER BY c DESC"):
        print(f"  {r['city']}{r['district']}  {r['d']:,}/{r['c']:,}")


def export_csv(db):
    rows = db.execute("SELECT * FROM listings WHERE status='done' ORDER BY id").fetchall()
    fields = [c for c in COLUMNS if c not in INTERNAL]
    with open(CSV_PATH, "w", newline="", encoding="utf-8-sig") as f:
        writer = csv.writer(f)
        writer.writerow(fields)
        writer.writerows([r[c] for c in fields] for r in rows)
    print(f"已匯出 {len(rows):,} 筆到 {CSV_PATH.name}")


def retry_photos(db):
    """2026-12-27 以前只認得 .jpg，用 .jpeg 等格式的房源都變成沒有照片。這些重抓一次，只做一輪。"""
    if get_meta(db, "photos_retried"):
        return
    n = db.execute("UPDATE listings SET recheck=1, tries=0 WHERE status='done' AND listed=1 AND COALESCE(images, '[]')='[]'").rowcount
    set_meta(db, "photos_retried", stamp())
    db.commit()
    print(f"[照片] {n:,} 間沒有照片的重新抓一次", flush=True)


def auto_update(db, client):
    """背景更新一輪：最新房源 → 核對清單上消失的 → 該掃的完整清單 → 剩下時間補之前沒抓完的。"""
    if hours_since(get_meta(db, "blocked_at")) < REST_HOURS:
        print(f"上次被網站限制，{REST_HOURS} 小時內不再抓取", flush=True)
        return False
    retry_photos(db)
    scan_new(db, client)
    crawl_details(db, client, None, None, fresh=True)
    crawl_details(db, client, ASK_MOST, None, missing=True)
    if hours_since(get_meta(db, "sweep_finished")) > SWEEP_HOURS:
        start_sweep(db)
        scan_lists(db, client, None)
        finish_sweep(db)
    crawl_details(db, client, None, None)
    return True


def loop(db, client, minutes=60):
    """不休息地一直抓，直到沒有待抓的房源；每隔 minutes 分鐘回頭看一次最新房源。"""
    while True:
        client.checked = time.monotonic()
        client.deadline = client.checked + minutes * 60
        try:
            if not auto_update(db, client):
                return
        except TimeUp:
            print("\n── 回頭看有沒有新房源 ──", flush=True)
            continue
        if not db.execute("SELECT 1 FROM listings WHERE status='pending' OR recheck=1 LIMIT 1").fetchone():
            print("\n全部抓完了。之後的新房源會由每小時的背景更新處理。")
            return


def keep_awake(on):
    """執行期間避免 Windows 自動睡眠（螢幕仍可關閉）。"""
    if sys.platform == "win32":
        ctypes.windll.kernel32.SetThreadExecutionState(0x80000001 if on else 0x80000000)


def main(argv=None):
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="replace")
    p = argparse.ArgumentParser(description="RentWise 591 雙北租屋爬蟲")
    p.add_argument("--limit", type=int, help="這次最多抓幾筆詳細資料")
    p.add_argument("--only", nargs="+", metavar="行政區", help="只抓指定行政區，例如 士林區")
    p.add_argument("--delay", type=float, default=3.0, help="每頁間隔秒數，預設 3，最少 2")
    p.add_argument("--refresh", action="store_true", help="重新掃描清單")
    p.add_argument("--loop", action="store_true", help="一直抓到全部抓完")
    p.add_argument("--auto", action="store_true", help="背景更新一輪")
    p.add_argument("--minutes", type=float, help="最多執行幾分鐘，時間到就存檔結束")
    p.add_argument("--status", action="store_true", help="顯示進度")
    p.add_argument("--export", action="store_true", help="匯出 CSV")
    a = p.parse_args(argv)

    known = {name for sections in SECTIONS.values() for name in sections.values()}
    if a.only and set(a.only) - known:
        p.error("找不到行政區：" + "、".join(set(a.only) - known))

    db = open_db()
    if a.status:
        return show_status(db)
    if a.export:
        return export_csv(db)
    lock = OnlyOne(HERE / "crawler.lock")
    if not lock.acquire():
        print("已經有一個爬蟲在執行，這次不重複啟動。")
        return db.close()
    if a.refresh:
        db.execute("DELETE FROM meta WHERE key='sweep_started'")
        start_sweep(db)

    client = Client(max(2.0, a.delay), a.minutes)
    keep_awake(not a.auto)      # 背景更新不阻止電腦睡眠
    try:
        if a.auto:
            return auto_update(db, client)
        if a.loop:
            return loop(db, client)
        scan_lists(db, client, a.only)
        finish_sweep(db)
        crawl_details(db, client, a.limit, a.only)
        print("\n這次的工作完成了。")
    except TimeUp:
        print("\n這次的時間到了，進度都存好了，下次接續。")
    except KeyboardInterrupt:
        print("\n已暫停，進度都存好了。再執行一次就會接著抓。")
    except Blocked as e:
        set_meta(db, "blocked_at", stamp())
        db.commit()
        print(f"\n已停止：{e}\n進度都存好了。請先隔幾小時再試；若持續發生，請向 591 授權窗口確認。")
    finally:
        keep_awake(False)
        show_status(db)
        if not a.auto:
            export_csv(db)
        db.close()
        lock.close()


if __name__ == "__main__":
    main()
