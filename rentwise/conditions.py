"""市場條件分析的數字：哪些租屋條件最難被滿足。全部來自真實刊登，不含使用者資料。

這裡準備每一間房源的五個欄位和兩份固定試算，篩選和畫圖在瀏覽器做（assets/insights），一選就更新，不用等伺服器。
"""

import json
import sqlite3
from contextlib import closing
from itertools import product

import numpy as np
import pandas as pd

from rentwise import market, paths, relax
from rentwise.marketing import KINDS
from rentwise.walk import SPEED

ROOMS = ["獨立套房", "分租套房"]                    # 畫面上合稱套房
FEW = 12                                            # 少於這麼多間，當作選擇太少。找房頁一頁顯示 12 間（app.py 的 PAGE），湊不滿一頁
CHECKED = (8, 20)                                   # 門檻換成這兩個再算一次，看結論會不會變
BUDGETS = (10_000, 12_000, 15_000, 18_000, 20_000)
WALK, WIDER = 10, 15                                # 分鐘
AREA_LEAST, GROUP_LEAST, BIG = 50, 30, .02          # 行政區至少幾間才試算、每組至少幾則才比中位數、改變多少算大


def homes(fair, names):
    """每間房源的行政區、房型、租金、坪數、步行公尺（沒有是 -1）和設備（1 電梯、2 陽台）。"""
    has = lambda name: fair[name].eq(1).astype(int)
    return {"a": fair["district"].map({n: i for i, n in enumerate(names)}).tolist(), "k": fair["kind"].map(KINDS.index).tolist(), "r": fair["rent"].astype(int).tolist(),
            "p": [None if x != x else round(float(x), 1) for x in fair["ping"].astype(float)], "w": [-1 if x != x else int(x) for x in fair["walk_m"].astype(float)],
            "f": (has("has_elevator") + 2 * has("has_balcony")).tolist()}


def scenarios(fair):
    """換很多種搜尋條件試算，看放寬哪一項最有用。只看套房。

    每種情境是一個行政區、一個預算，加上捷運、電梯、陽台至少一項。比例和中位數都只算原本不到 FEW 間的情境。
    """
    rooms, near = fair[fair["kind"].isin(ROOMS)], relax.areas()
    counts = rooms["district"].value_counts()
    names, rows = [n for n in near if counts.get(n, 0) >= AREA_LEAST], []
    for name in names:
        around = rooms[rooms["district"].isin([name, *near[name][1]])]
        mine, rent, walk = (around["district"] == name).to_numpy(), around["rent"].to_numpy(float), around["walk_m"].to_numpy(float)
        lift, balcony, every = (around["has_elevator"] == 1).to_numpy(), (around["has_balcony"] == 1).to_numpy(), np.ones(len(around), bool)
        for budget, w, e, b in product(BUDGETS, *[(False, True)] * 3):
            if not (w or e or b):
                continue

            def count(area=mine, top=budget, minutes=WALK if w else None, need_lift=e, need_balcony=b):
                return int((area & (rent <= top) & (walk <= minutes * SPEED if minutes else every) & (lift if need_lift else every) & (balcony if need_balcony else every)).sum())
            rows.append({"now": count(), "不限電梯": count(need_lift=False) if e else None, "加入相鄰行政區": count(area=every), "不限陽台": count(need_balcony=False) if b else None,
                         "不限捷運距離": count(minutes=None) if w else None, "月租提高 10%": count(top=budget * 1.1), f"步行放寬到 {WIDER} 分鐘": count(minutes=WIDER) if w else None})
    table = pd.DataFrame(rows, columns=["now", "不限電梯", "加入相鄰行政區", "不限陽台", "不限捷運距離", "月租提高 10%", f"步行放寬到 {WIDER} 分鐘"]).astype(float)
    checked = [{"enough": n, "rows": {x["name"]: x["share"] for x in rescued(table, n)}} for n in CHECKED]
    return {"all": len(table), "few": int((table["now"] < FEW).sum()), "areas": len(names), "budgets": len(BUDGETS), "enough": FEW, "rows": rescued(table), "checked": checked}


def rescued(table, enough=FEW):
    """原本不到 enough 間的情境裡，每種放寬方式讓幾成達到門檻。table 的 now 是原本的間數，其他每欄是放寬後的間數，不適用的是空的。"""
    few, out = table[table["now"] < enough], []
    for name in table.columns.drop("now"):
        used = few[few[name].notna()]
        if len(used):
            done = int((used[name] >= enough).sum())
            out.append({"name": name, "share": round(done / len(used) * 100), "done": done, "more": round(float((used[name] - used["now"]).median())), "of": len(used)})
    return sorted(out, key=lambda x: -x["share"])


def repeats(path, shown):
    """重複刊登對統計的影響。刊登重複率和規格相近率的分母與規則都不同，不能相加。"""
    with closing(sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True, timeout=15)) as db:
        raw = pd.read_sql("SELECT district, kind, rent, is_duplicate FROM listings WHERE listed = 1 AND is_outlier = 0 AND is_commercial = 0", db)
    keys = ["district", "kind"]
    t = pd.DataFrame({"before": raw.groupby(keys)["rent"].median(), "after": raw[raw["is_duplicate"] == 0].groupby(keys)["rent"].median(), "of": raw.groupby(keys).size(), "less": raw.groupby(keys)["is_duplicate"].sum()})
    t = t[(t["of"] >= GROUP_LEAST) & t["after"].notna()]
    change = t["after"] / t["before"] - 1
    top = t.loc[change[change != 0].abs().sort_values(ascending=False, kind="stable").index[:6]]
    return {"raw": len(raw), "dup": int(raw["is_duplicate"].sum()), "shown": len(shown), "alike": int(relax.alike(shown).nunique()), "groups": len(t), "changed": int((change != 0).sum()), "big": int((change.abs() >= BIG).sum()),
            "most": round(float(change.abs().max()) * 100, 1) if len(t) else 0, "rows": [[*i, int(r.before), int(r.after), int(r.of), int(r.less)] for i, r in top.iterrows()]}


def build(shown, path):
    """送到瀏覽器的全部資料。shown 是網站上看得到的房源（store.ready）。"""
    fair, near = market.fair(shown), relax.areas()
    names = [n for n in near if (fair["district"] == n).any()]
    fair = fair[fair["district"].isin(names) & fair["kind"].isin(KINDS)]
    shapes = json.loads(paths.DISTRICTS_FILE.read_text(encoding="utf-8"))
    return {"homes": homes(fair, names), "areas": [{"n": n, "c": near[n][0], "near": [names.index(b) for b in near[n][1] if b in names]} for n in names], "kinds": KINDS, "speed": SPEED,
            "shapes": {x["name"]: x["rings"] for x in shapes}, "scenarios": scenarios(fair), "repeats": repeats(path, shown)}
