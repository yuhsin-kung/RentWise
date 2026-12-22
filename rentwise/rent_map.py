"""租金地圖：各區行情的統計，和給瀏覽器畫地圖用的資料。

行情一定只看同一種房型。混在一起算會誤導：某區整層住家多，中位數就會高，不代表那裡的套房貴。
"""

import json

import streamlit as st

from rentwise.paths import DISTRICTS_FILE, ROOT
from rentwise.social_housing import CONFIRMED

FOLDER = ROOT / "assets" / "map"
ENOUGH = 5              # 少於這個間數就不算行情
STEPS = 5               # 底色分幾級
DEFAULT_KIND = "獨立套房"
MOST = 12               # 點一下最多列出幾間


def shapes():
    return json.loads(DISTRICTS_FILE.read_text(encoding="utf-8"))


def district_stats(df, kind):
    """各區這種房型的開價中位數，便宜的在前。社會住宅和扣掉補助後的開價不算。樣本太少的不列。"""
    same = df[(df["kind"] == kind) & (df["social_housing"] != CONFIRMED) & ~df["after_subsidy"]]
    out = same.groupby(["city", "district"])["rent"].agg(median="median", total="size").reset_index()
    out = out[out["total"] >= ENOUGH].copy()
    out["median"] = out["median"].round(-2).astype(int)
    # 依排名平均分級，免得一兩個特別貴的區把其他區都壓成同一色
    out["step"] = ((out["median"].rank(method="min") - 1) * STEPS // max(len(out), 1)).astype(int)
    return out.sort_values(["median", "district"]).reset_index(drop=True)


def legend(stats):
    """每一級底色代表的租金範圍。"""
    return [(int(step), int(x["median"].min()), int(x["median"].max())) for step, x in stats.groupby("step")]


def points(found):
    """房源：[編號, 緯度, 經度, 租金, 顏色]。顏色 1 低於行情、2 高於行情、0 其他。沒有座標的不畫。"""
    here = found.dropna(subset=["lat", "lng"])
    tone = here["below_market"].astype(int) + here["above_market"].astype(int) * 2
    return [list(x) for x in zip(here["id"].astype(int).tolist(), here["lat"].round(5).tolist(), here["lng"].round(5).tolist(),
                                 here["rent"].astype(int).tolist(), tone.tolist())]


def payload(found, stats, chosen=()):
    """chosen：已選的行政區，地圖一打開就對準那裡。"""
    lookup = {(x.city, x.district): x for x in stats.itertuples()}
    placed = found.dropna(subset=["lat", "lng"])
    centers = placed.groupby(["city", "district"])[["lat", "lng"]].median()
    counts = found.groupby(["city", "district"]).size()
    areas = []
    for shape in shapes():
        key = shape["city"], shape["name"]
        stat = lookup.get(key)
        areas.append({"name": shape["name"], "rings": shape["rings"], "count": int(counts.get(key, 0)),
                      "at": centers.loc[key].round(5).tolist() if key in centers.index else None,
                      "median": int(stat.median) if stat else None, "step": int(stat.step) if stat else None})
    return {"areas": areas, "points": points(found), "focus": list(chosen)}


@st.cache_resource(show_spinner=False)
def component(changed):
    read = lambda name: (FOLDER / name).read_text(encoding="utf-8")
    return st.components.v2.component("rent_map", html='<div class="map"></div>', css=read("leaflet.css") + read("map.css"),
                                      js=read("leaflet.js") + "\n" + read("map.js"), isolate_styles=False)


def show(data, key):
    """畫出地圖，回傳使用者點到的房源編號。"""
    changed = max(x.stat().st_mtime for x in FOLDER.iterdir())
    result = component(changed)(data=data, key=key, height="content", default={"picked": []}, on_picked_change=lambda: None)
    return [x for x in (result.picked or []) if isinstance(x, (int, float))]


def explain(kind, missing):
    text = f"底色代表各區{kind}的開價中位數，顏色越深，開價越高。地圖依刊登資訊標示位置，實際地址可能略有不同。"
    return text + (f"另有 {missing:,} 間房源缺少座標，未顯示在地圖上。" if missing else "")
