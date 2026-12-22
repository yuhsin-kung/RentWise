"""產生公開示範版的資料：demo/demo.db 和 demo/rent_model.joblib。

    uv run python demo/build.py

房源全部是虛構的：標題、描述、路名和規格由這支程式隨機組合，沒有用到任何一間 591 房源的內容。
位置是捷運站附近的隨機路口，租金是模型預估再加上隨機誤差。需要本機的步行路網和訓練好的模型。
"""

import json
import shutil
import sqlite3
import sys
from contextlib import closing
from datetime import date, timedelta
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

from rentwise import paths  # noqa: E402
from rentwise.clean import clean_listings  # noqa: E402
from rentwise.predict import load_model, predict_rent, rent_range  # noqa: E402
from rentwise.social_housing import CONFIRMED  # noqa: E402
from rentwise.walk import WALK_FILE, WalkMap  # noqa: E402

TOTAL, SEED, FIRST_ID = 900, 7, 9_000_001
KINDS = {"獨立套房": .38, "整層住家": .27, "分租套房": .21, "雅房": .14}
DISTRICTS = {"大安區": 9, "中山區": 9, "中正區": 7, "信義區": 7, "松山區": 6, "文山區": 6, "士林區": 6, "內湖區": 6, "萬華區": 4, "大同區": 4, "北投區": 4, "南港區": 3,
             "板橋區": 7, "新店區": 5, "中和區": 5, "永和區": 5, "三重區": 5, "新莊區": 5, "淡水區": 4, "蘆洲區": 3, "土城區": 3, "汐止區": 2}
ROADS = ["示範路一段", "示範路二段", "範例街", "樣本路", "虛構街", "練習路"]          # 一看就知道不是真的地址


def in_ring(lat, lng, ring):
    """每個點在不在圈裡（射線法）。"""
    y, x = np.array(ring).T
    y2, x2 = np.roll(y, -1), np.roll(x, -1)
    inside = np.zeros(len(lat), bool)
    for a, b, c, d in zip(y, x, y2, x2):
        cross = (a > lat) != (c > lat)
        inside[cross] ^= lng[cross] < (d - b) * (lat[cross] - a) / (c - a) + b
    return inside


def places(rng):
    """捷運站附近的隨機路口，照各區比例抽。"""
    walker = WalkMap()
    spots = np.load(WALK_FILE)["coords"][walker.main]
    far = walker.dist[walker.main]
    pool = np.flatnonzero((far > 80) & (far < 2400))
    chance = np.where(far[pool] < 1100, 1.0, .15)
    pool = rng.choice(pool, 60_000, replace=False, p=chance / chance.sum())
    lat, lng = spots[pool].T
    out = []
    for area in json.loads(paths.DISTRICTS_FILE.read_text(encoding="utf-8")):
        if area["name"] in DISTRICTS:
            inside = np.zeros(len(lat), bool)
            for ring in area["rings"]:
                inside |= in_ring(lat, lng, ring)
            count = round(TOTAL * DISTRICTS[area["name"]] / sum(DISTRICTS.values()))
            for i in rng.choice(np.flatnonzero(inside), count, replace=False):
                out.append({"city": area["city"], "district": area["name"], "lat": round(lat[i], 6), "lng": round(lng[i], 6)})
    rng.shuffle(out)
    found = walker.nearest([x["lat"] for x in out], [x["lng"] for x in out])
    return pd.DataFrame(out).join(found)


def photos(rng):
    """每種空間的照片網址，輪流取用，相鄰的房源才不會一樣。"""
    pools = {}
    for line in (HERE / "photos.txt").read_text(encoding="utf-8").splitlines():
        if line.startswith("photo-"):
            pools[space].append("https://images.unsplash.com/" + line.split()[0])
        elif line and not line.startswith("#"):
            space = line.strip()
            pools[space] = []
    turn = {k: 0 for k in pools}

    def take(space):
        if turn[space] % len(pools[space]) == 0:
            rng.shuffle(pools[space])
        turn[space] += 1
        return pools[space][(turn[space] - 1) % len(pools[space])]
    return take


def describe(rng, p, f):
    """房東的描述。句子都是自己編的，刻意混進常見的雷點，讓避雷分析有東西可以看。"""
    yes = lambda chance: rng.random() < chance
    pick = lambda *options: str(rng.choice(options))
    kind, station, minutes = f["kind"], p.walk_station, max(1, round(p.walk_m / 80))
    shared = kind in ("分租套房", "雅房")
    said = [pick(*{"整層住家": ("格局方正，客廳和房間分開。", "適合小家庭或朋友合租。", "屋況保持得不錯，隨時可以看房。"),
                   "獨立套房": ("獨立門牌，自己住很單純。", "套房重新粉刷過，乾淨舒適。", "空間好利用，一個人住剛好。"),
                   "分租套房": ("房間有自己的衛浴，客廳和廚房共用。", "分租套房，出入單純。"),
                   "雅房": ("衛浴共用，每週有人打掃。", "雅房出租，預算有限的同學可以考慮。")}[kind])]
    if minutes <= 12:
        said.append(pick(f"走路到{station}站約 {minutes} 分鐘。", f"離{station}站很近，上班上課方便。", "生活機能好，買東西吃飯都方便。"))
    elif yes(.3):
        said.append("近捷運，交通方便。")               # 其實不近，讓系統抓出來
    subsidy = rng.random()
    said += [pick("可租補、可報稅。", "可申請租金補貼。", "歡迎租補，可入籍。")] if subsidy < .36 else ["恕不提供租補，也不能報稅。"] if subsidy < .41 else ["租補可以討論。"] if subsidy < .43 else []
    if kind != "整層住家":
        if yes(.08):
            said.append("房間沒有對外窗，有抽風機。")
        elif yes(.4):
            said.append(pick("有對外窗，採光不錯。", "大面採光窗，白天不用開燈。"))
    if kind in ("分租套房", "雅房") and yes(.07):
        said.append("木板隔間，請住戶晚上放低音量。")
    if shared and yes(.55):
        said.append(pick("目前室友是兩位女生，都是上班族。", "現住室友 1 男 1 女，都是學生。", "目前室友三位男生，作息正常。", "室友皆為女生，生活單純。"))
        said.append(pick("水電由室友平均分攤。", "公共區域大家輪流打掃。", "冰箱、洗衣機共用。"))
    if shared and f["women"]:
        said.append("限女性。")
    if yes(.07):
        said.append(f"退租時收清潔費 {pick('1,000', '1,500', '2,000')} 元。")
    if yes(.05):
        said.append(pick("樓下是小吃店，晚上會有一點聲音。", "靠近大馬路，車聲比較明顯。"))
    if yes(.04):
        said.append("牆角之前有滲水，已經處理過。")
    if yes(.02):
        said.append("看房前請先付訂金保留。")
    if kind == "整層住家" and yes(.05):
        said.append("租金一次繳半年可以再談。")
    if f["pet"]:
        said.append(pick("可養貓。", "可養寵物，請先告知。"))
    said.append(pick("有興趣歡迎預約看房。", "看房請提前一天約。", "短租請勿打擾。", "可以立即入住。"))
    return "\n".join(said)


def title(rng, p, f):
    minutes = p.walk_m / 80
    noun = {"整層住家": ["兩房公寓" if f["rooms"] == 2 else "三房住家" if f["rooms"] == 3 else "一房一廳" if f["rooms"] == 1 else "四房大空間"],
            "獨立套房": ["獨立套房", "小資套房", "陽台套房" if f["balcony"] else "一人套房"], "分租套房": ["分租套房", "衛浴獨立套房"], "雅房": ["單人雅房", "學生雅房"]}[f["kind"]]
    lead = [f"近{p.walk_station}站", f"{p.walk_station}站走路可到"] if minutes <= 12 else [f"{p.district[:2]}安靜巷弄", f"{p.district[:2]}生活圈"]
    more = ["採光好", "家具齊全", "屋況乾淨", "出入單純", "近市場", "可開伙" if f["cook"] else "拎包入住"] + (["寵物友善"] if f["pet"] else [])
    return f"{rng.choice(lead)} {rng.choice(more)} {rng.choice(noun)}"


def make(rng):
    spots, take, today, rows = places(rng), photos(rng), date.today(), []
    for i, p in enumerate(spots.itertuples()):
        kind = str(rng.choice(list(KINDS), p=list(KINDS.values())))
        whole, lift = kind == "整層住家", rng.random() < .5
        rooms = int(rng.choice([1, 2, 3, 4], p=[.2, .4, .33, .07])) if whole else None
        ping = {1: 13, 2: 22, 3: 31, 4: 43}[rooms] * rng.normal(1, .12) if whole else {"獨立套房": 7.8, "分租套房": 6.2, "雅房": 5}[kind] * np.exp(rng.normal(0, .28))
        total = int(rng.integers(7, 19)) if lift else int(rng.integers(4, 6))
        level = int(rng.integers(1, total + 1))
        top = not lift and rng.random() < .11
        low = not top and rng.random() < .012
        f = dict(kind=kind, rooms=rooms, balcony=rng.random() < (.9 if whole else .35), cook=rng.random() < (.93 if whole else .45), pet=rng.random() < .24,
                 women=rng.random() < .22)
        items = {"冷氣": .98, "熱水器": .97, "冰箱": .85, "洗衣機": .82, "電視": .4, "天然瓦斯": .5 if whole else .15, "網路": .6, "第四台": .35,
                 "床": .75 if whole else .96, "衣櫃": .75 if whole else .93, "沙發": .75 if whole else .1}
        have = [k for k, chance in items.items() if rng.random() < chance]
        lack = [k for k in items if k not in have]
        (have if f["balcony"] else lack).append("1陽台" if f["balcony"] else "陽台")
        (have if lift else lack).append("電梯")
        near, social = p.walk_m < 950, rng.random() < .02
        agent = rng.random() < .6
        included = [k for k, chance in (("管理費", .2), ("水費", .35 if not whole else .05), ("網路", .45 if not whole else .05), ("車位租金", .06 if whole else 0)) if rng.random() < chance]
        spaces = ["empty" if whole and rng.random() < .15 else "living" if whole else "studio" if kind == "獨立套房" and rng.random() < .6 else "room"]
        spaces += ["room", "kitchen", "bath", "room", "kitchen"][:int(rng.integers(3, 6))] if whole else ["bath"] + ["desk"] * (rng.random() < .6) + ["kitchen"] * f["cook"]
        road = str(rng.choice(ROADS, p=[.25, .2, .2, .15, .1, .1]))
        rows.append(dict(
            id=FIRST_ID + i, city=p.city, district=p.district, kind=kind, title=("社會住宅 " if social else "") + title(rng, p, f), url="", address=f"{p.district}{road}（虛構地址）", road=road,
            lat=p.lat, lng=p.lng, rent=10_000, ping=round(float(max(ping, 2.8)), 1), deposit=str(rng.choice(["二個月租金", "一個月租金", "面議"], p=[.9, .07, .03])),
            management_fee=None if rng.random() < .45 else f"{int(rng.choice([500, 800, 1000, 1500, 2000]) * (1.4 if whole else .6)) // 100 * 100:,}元/月" if lift and "管理費" not in included else "無",
            water_fee=None if "水費" in included or rng.random() < .5 else str(rng.choice(["臺水繳費", "100元/月", "200元/月", "平分賬單"], p=[.6, .15, .1, .15])),
            electric_fee=None if rng.random() < .3 else "臺電繳費" if whole or rng.random() < .5 else str(rng.choice(["平均5元/度", "平均6元/度", "平均7元/度", "平分賬單"], p=[.4, .2, .1, .3])),
            service_fee=(str(rng.choice(["收取服務費", "半個月租金", "1個月租金"], p=[.55, .4, .05])) if agent else str(rng.choice(["不收服務費", ""]))) or None,
            rent_includes="、".join(included) or None, layout=f"{rooms}房{min(rooms, 2)}廳{1 if rooms < 3 else 2}衛" if whole else None,
            floor="頂層加蓋" if top else "B1" if low else f"{level}F", total_floor=total, building_type="電梯大樓" if lift else "公寓",
            age=None if rng.random() < .4 else f"{int(rng.integers(2, 22) if lift else rng.integers(28, 52))}年", elevator="有" if lift else "無", balcony="1陽台" if f["balcony"] else None,
            cooking="可開伙" if f["cook"] else "不可開伙", pets="可養寵物" if f["pet"] else "不可養寵物", min_lease=str(rng.choice(["一年", "半年", "兩年"], p=[.93, .04, .03])), move_in="可隨時遷入",
            metro=f"{p.walk_station}站" if near else None, metro_distance_m=round(p.walk_m * rng.uniform(.68, .85)) if near else np.nan,
            tags="、".join(x for x, ok in (("近捷運", near), ("有電梯", lift), ("可開伙", f["cook"]), ("可養寵物", f["pet"])) if ok) or None,
            equipment="、".join(have), equipment_missing="、".join(lack),
            description=("這是社會住宅包租代管物件，承租人須符合社會住宅資格。\n" if social else "") + describe(rng, p, f), images=json.dumps([take(s) for s in spaces]),
            poster_type="仲介" if agent else "屋主", extra=json.dumps({"裝潢程度": str(rng.choice(["簡易裝潢", "中檔裝潢", "高檔裝潢"], p=[.6, .34, .06])), "身份要求": "學生、上班族"}, ensure_ascii=False),
            posted_at=(today - timedelta(days=int(rng.integers(0, 21)))).isoformat(), updated_at=None, previous_rent=np.nan, listed=1,
            walk_m=p.walk_m, walk_station=p.walk_station, walk_exit=p.walk_exit))
    return pd.DataFrame(rows).sample(frac=1, random_state=SEED).reset_index(drop=True)


def price(raw, bundle, rng):
    """開價 = 模型預估 × 隨機誤差，另外各放一些明顯偏低和偏高的。"""
    predicted = predict_rent(bundle, clean_listings(raw))
    noise = np.exp(rng.normal(0, .1, len(raw)))
    draw = rng.random(len(raw))
    noise = np.where(draw < .07, rng.uniform(.66, .8, len(raw)), np.where(draw > .93, rng.uniform(1.25, 1.5, len(raw)), noise))
    noise = np.where(raw["title"].str.startswith("社會住宅"), .68, noise)
    step = np.where(raw["kind"] == "整層住家", 1000, 500)
    raw["rent"] = np.maximum((predicted * noise / step).round() * step, 4000).astype(int)
    cut = rng.random(len(raw)) < .05
    raw.loc[cut, "previous_rent"] = raw["rent"] + step
    # 少數房東把扣掉補助後的金額當成開價
    for i in raw.index[~raw["title"].str.startswith("社會住宅") & (raw["kind"] == "獨立套房")][:4]:
        raw.loc[i, "description"] = f"租補後 {raw.loc[i, 'rent']:,} 元，補助前 {raw.loc[i, 'rent'] + 3600:,} 元。\n" + raw.loc[i, "description"]
    return raw


def main():
    rng, bundle = np.random.default_rng(SEED), load_model(paths.MODEL_FILE)
    df = clean_listings(price(make(rng), bundle, rng))
    df[["is_duplicate", "maybe_duplicate", "is_outlier", "is_commercial"]] = 0
    predicted = predict_rent(bundle, df).where(df["social_housing"] != CONFIRMED)
    limits = [rent_range(p, k, bundle["bands"]) for p, k in zip(predicted, df["kind"])]
    ranges = pd.DataFrame({"id": df["id"], "predicted_rent": predicted, "rent_low": [r and r[0] for r in limits], "rent_high": [r and r[1] for r in limits]})
    with closing(sqlite3.connect(f"file:{paths.APP_DB.as_posix()}?mode=ro", uri=True)) as db:
        index = pd.read_sql("SELECT * FROM rent_index", db)         # 臺北市政府的公開資料，是真的
    target = HERE / "demo.db"
    target.unlink(missing_ok=True)
    with closing(sqlite3.connect(target)) as db, db:
        df.to_sql("listings", db, index=False)
        ranges.to_sql("predictions", db, index=False)
        index.to_sql("rent_index", db, index=False)
    shutil.copyfile(paths.MODEL_FILE, HERE / "rent_model.joblib")
    print(f"{len(df)} 間虛構房源，{target.stat().st_size / 1024:.0f} KB")


if __name__ == "__main__":
    main()
