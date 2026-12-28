"""找房地圖：以學校、捷運站或行政區為中心，畫出每一間的租金、捷運站和搜尋範圍。

地圖上不放平均租金：同一區甚至同一站附近，中間一半的房源就差了中位數的一半，參考價值低。各區行情在行情頁。
每一間的顏色是和條件相近的房源比，不是和整區比。
"""

import json

import numpy as np
import streamlit as st

from rentwise import transit
from rentwise.paths import DISTRICTS_FILE, ROOT
from rentwise.social_housing import CONFIRMED
from rentwise.walk import SPEED, to_xy

FOLDER = ROOT / "assets" / "map"
ENOUGH = 5              # 少於這個間數就不算行情
DEFAULT_KIND = "獨立套房"
NEAREST, FARTHEST, STEP = .5, 5.0, .5      # 搜尋半徑可以拉的範圍（公里，直線距離）
NEAR = 1.5              # 一打開先看幾公里內的
WALKABLE = 2            # 超過幾公里就不說走路多久
LISTED = 30             # 旁邊最多列出幾間
UNKNOWN = 3             # 顏色：無法比較預估租金


def shapes():
    return json.loads(DISTRICTS_FILE.read_text(encoding="utf-8"))


def points(found):
    """房源：[編號, 緯度, 經度, 租金, 顏色]。顏色 0 在預估範圍內、1 比預估範圍低、2 高於預估範圍、3 無法比較。沒有座標的不畫。"""
    here = found.dropna(subset=["lat", "lng"])
    unknown = here["predicted_rent"].isna() | (here["social_housing"] == CONFIRMED) | here["after_subsidy"]
    tone = (here["below_market"].astype(int) + here["above_market"].astype(int) * 2).mask(unknown, UNKNOWN)
    return [list(x) for x in zip(here["id"].astype(int).tolist(), here["lat"].round(5).tolist(), here["lng"].round(5).tolist(),
                                 here["rent"].astype(int).tolist(), tone.tolist())]


def away(df, place):
    """每一間離學校或捷運站幾公里，直線距離。沒有座標的是 NaN。"""
    gap = to_xy(df["lat"].to_numpy(float), df["lng"].to_numpy(float)) - to_xy(*[np.array([x], float) for x in transit.places()[place]])
    return np.hypot(gap[:, 0], gap[:, 1]) / 1000


def far(near):
    """半徑旁邊的說明：走過去大約多久，和通勤時間用同一個算法。"""
    meters = near * 1000 * transit.DETOUR
    return f"走路約 {meters / SPEED:.0f} 分鐘" if near <= WALKABLE else f"公車或騎車約 {float(transit.leg(meters)):.0f} 分鐘"


def payload(found, place=None, chosen=(), near=NEAR):
    """place：學校或捷運站，地圖以它為中心，畫出 near 公里的範圍。沒有的話就對準 chosen 這幾個行政區。"""
    center = None
    if place:
        at = transit.places()[place]
        center = {"name": transit.short(place).removeprefix("捷運").removesuffix("外雙溪校區"), "at": list(at), "rings": [[f"{near:g} 公里", round(near * 1000)]]}
    stations = [[name.removeprefix("捷運"), *at] for name, at in transit.places().items() if name.startswith("捷運") and name != place]
    return {"points": points(found), "center": center, "stations": stations, "areas": [{"name": x["name"], "rings": x["rings"]} for x in shapes() if x["name"] in chosen]}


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


def around(f, place=None):
    """詳細頁的位置圖要標的點：這間、最近的捷運站、選的目的地。沒有可靠的座標就回傳空的。"""
    if f.get("misplaced") or f.get("lat") is None or f.get("lng") is None:
        return []
    known, marks = transit.places(), [{"at": [float(f["lat"]), float(f["lng"])], "name": "這間", "note": "", "kind": "this"}]
    station = f"捷運{(f.get('walk_station') or '').removesuffix('站')}站"
    if station in known and f.get("walk_m") is not None:
        marks.append({"at": list(known[station]), "name": station.removeprefix("捷運"), "note": f"走路 {max(1, round(f['walk_m'] / SPEED))} 分鐘", "kind": "stop"})
    if place in known and place != station and f.get("commute") is not None:
        marks.append({"at": list(known[place]), "name": transit.short(place).removeprefix("捷運").removesuffix("外雙溪校區"), "note": f"約 {f['commute']:.0f} 分鐘", "kind": "goal"})
    return marks


@st.cache_resource(show_spinner=False)
def home_component(changed):
    read = lambda name: (FOLDER / name).read_text(encoding="utf-8")
    return st.components.v2.component("home_map", html='<div class="homemap" role="img" aria-label="這間房源的位置圖"></div>', css=read("leaflet.css") + read("home.css"),
                                      js=read("leaflet.js") + "\n" + read("home.js"), isolate_styles=False)


def show_home(marks):
    home_component(max(x.stat().st_mtime for x in FOLDER.iterdir()))(data={"marks": marks}, key="home_map", height="content")


def explain(place, missing):
    text = "搜尋半徑是直線距離，不等於實際步行距離；步行與車程時間為估算。" if place else ""
    text += "顏色代表開價和預估範圍的比較結果。位置依刊登資訊標示，實際地址可能略有不同。"
    return text + (f"另有 {missing:,} 間房源缺少座標或位置可能標錯，未顯示在地圖上。" if missing else "")
