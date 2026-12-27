"""找出地圖位置標錯的房源：座標落在自己寫的行政區外面，而且離邊界很遠。

有些房東在 591 把地圖點錯，例如標題寫板橋車站，位置卻在永和，步行時間和通勤時間就全都是錯的。
"""

import json

import numpy as np
import pandas as pd

from rentwise import paths

FAR = 500           # 公尺；行政區界線有簡化過，剛好在邊界旁邊的不算
WRONG = "地圖位置可能有誤"
USELESS = ["lat", "lng", "walk_m", "walk_station", "walk_exit", "metro", "metro_distance_m"]       # 位置錯了，這些也跟著錯


def outside(lat, lng, rings):
    """每個點在行政區外面幾公尺，在裡面是 0。rings 是一圈圈的 [緯度, 經度]。"""
    x, y = np.asarray(lng, float) * 100_850, np.asarray(lat, float) * 110_780
    inside, gap = np.zeros(len(x), bool), np.full(len(x), np.inf)
    for ring in rings:
        line = np.array(ring, float)[:, ::-1] * [100_850, 110_780]
        crossed = np.zeros(len(x), bool)
        for (x1, y1), (x2, y2) in zip(line, np.roll(line, -1, axis=0)):
            if y1 != y2:
                crossed ^= ((y1 > y) != (y2 > y)) & (x < (x2 - x1) * (y - y1) / (y2 - y1) + x1)
            length = (x2 - x1) ** 2 + (y2 - y1) ** 2
            along = np.clip(((x - x1) * (x2 - x1) + (y - y1) * (y2 - y1)) / length, 0, 1) if length else 0
            gap = np.minimum(gap, np.hypot(x - x1 - along * (x2 - x1), y - y1 - along * (y2 - y1)))
        inside |= crossed
    return np.where(inside, 0, gap)


def misplaced(df):
    """位置和行政區對不起來的房源。沒有座標的不算標錯。"""
    out = pd.Series(False, index=df.index)
    for area in json.loads(paths.DISTRICTS_FILE.read_text(encoding="utf-8")):
        here = df[(df["city"] == area["city"]) & (df["district"] == area["name"]) & df["lat"].notna() & df["lng"].notna()]
        if len(here):
            out[here.index] = outside(here["lat"], here["lng"], area["rings"]) > FAR
    return out
