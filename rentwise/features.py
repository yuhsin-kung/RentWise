"""租金模型的特徵。訓練和 App 預測共用這一份，避免兩邊算法不一致。"""

import json

import numpy as np
import pandas as pd

KINDS = ["整層住家", "獨立套房", "分租套房", "雅房"]
BUILDINGS = ["電梯大樓", "公寓", "透天厝", "別墅"]

NUMERIC = [
    "ping", "bedrooms", "baths", "floor_no", "total_floor", "age_years", "lat", "lng", "metro_distance_m", "walk_m",
]
FLAGS = [
    "has_elevator", "is_rooftop_addition", "is_basement", "has_balcony", "can_cook", "can_pet",
    "has_window", "female_only", "has_ac", "has_fridge", "has_washer", "has_heater", "has_bed",
    "has_wardrobe", "has_tv", "has_sofa", "has_internet", "has_gas",
    "includes_water", "includes_internet", "includes_management", "includes_parking",
]

# 標題與描述中和租金有關的說法。交叉驗證顯示有效（誤差中位數約降 0.7 個百分點）
WORDS = {
    "renovated": "全新|新裝潢|翻新|重新裝潢",
    "luxury": "豪華|豪宅|精裝|頂級|高級|名宅|設計師",
    "serviced": "飯店|酒店|商務|打掃|日租|一皮箱|一卡皮箱",
    "new_building": "新成屋|新屋|新建案",
    "view": "景觀|河景|山景|視野",
    "budget": "老公寓|簡單|便宜|超值|平價",
    "short_term": "短租|月租|短期",
    "bills_included": "全包|包水|含水電|含電",
    "subsidy": "租補|租屋補助",
    "taxable": "報稅|入籍|公司登記",
    "parking": "車位",
    "dry_bath": "乾濕分離",
    "duplex": "樓中樓|挑高",
    "terrace": "露台|露臺|庭院",
    "student": "學生|小資",
}


# 管理、設備與隔間的說法，從標題、描述、特色標籤和設備一起找
SERVICES = {
    "guard": "管理員|警衛|保全|物管|24H?管理|24小時管理",
    "trash": "代收垃圾|垃圾代收|收垃圾|子母車",
    "parcel": "代收包裹|包裹代收|代收信",
    "own_washer": "獨立洗|獨洗",
    "shared_washer": "共用洗",
    "own_balcony": "獨立陽台|獨陽|私人陽台",
    "kitchen": "流理台|廚具|中島",
    "facilities": "健身房|游泳池|交誼廳",
    "wood_wall": "木板|輕隔間|木隔",
    "brick_wall": "水泥|磚牆|RC隔",
    "bidet": "免治",
    "inverter": "變頻",
    "social_housing": "社會住宅|社宅|包租代管",
    "owner": "屋主直租",
    "short_term_ok": "可短租",
    "cable": "第四台",
    "coliving": "共居|共生|共享",
}

# 只從標題和描述找的房屋狀況
CONDITIONS = {
    "metro_joint": "捷運共構|共構|聯開",
    "unfurnished": "空屋|不含家具|無家具",
    "office_ok": "辦公|工作室",
    "smart_lock": "電子鎖|密碼鎖|智慧",
    "dishwasher": "洗碗機|烘碗",
    "dryer": "烘衣|乾衣|洗脫烘",
    "bathtub": "浴缸",
    "storage": "儲藏|更衣",
    "top_floor": "頂樓|頂加",
    "first_rental": "首租|首次出租|第一手",
    "university": "台大|師大|政大|大學",
}

# 到主要生活圈的直線距離（公里）
HUBS = {
    "taipei_main": (25.0478, 121.5170), "xinyi": (25.0360, 121.5670), "zhongxiao": (25.0416, 121.5438),
    "nanjing_fuxing": (25.0522, 121.5440), "neihu": (25.0800, 121.5750), "banqiao": (25.0143, 121.4637),
    "shilin": (25.0935, 121.5262), "gongguan": (25.0170, 121.5397),
}


def page_details(df):
    """591「更多資訊」裡的裝潢、坪數、隔間與限制。只取和租金金額無關的欄位，避免模型偷看答案。"""
    rows = [json.loads(s) if isinstance(s, str) and s else {} for s in (df["extra"] if "extra" in df else [None] * len(df))]
    col = lambda k: pd.Series([r.get(k) or "" for r in rows], index=df.index, dtype=object)
    has = lambda k, word: col(k).str.contains(word).astype(float)
    out = pd.DataFrame(index=df.index)
    first = lambda s, table: next((v for word, v in table if word in s), np.nan)
    out["decoration"] = col("裝潢程度").map(lambda s: first(s, (("簡易", 1), ("中檔", 2), ("高檔", 3)))).astype(float)
    for name, word in (("under_1y", "一年內"), ("given", ".")):
        out[f"decorated_{name}"] = has("裝潢時間", word)
    area = lambda k: pd.to_numeric(col(k).str.extract(r"([\d.]+)坪")[0], errors="coerce").where(lambda v: v <= 500)      # 有人把 6 坪雅房填成 25749 坪
    out["building_ping"] = area("建物坪數")
    for name, word in (("cement", "水泥"), ("brick", "磚"), ("wood", "木"), ("light", "輕")):
        out[f"wall_{name}"] = has("隔間材料", word)
    out["any_gender"] = has("性別", "皆可")
    out["students_ok"] = has("身份要求", "學生")
    out["families_ok"] = has("身份要求", "家庭")
    out["residential_use"] = has("法定用途", "住")
    out["special_layout"] = has("特殊房型", ".")
    out["flat_parking"] = has("汽車位", "平面")
    out["machine_parking"] = has("汽車位", "機械")
    out["parking_extra"] = has("車位租金", "另計|元")       # 車位另外收費，租金不含
    out["decoration_age"] = col("裝潢時間").map({"半年內": .5, "一年內": 1, "三年內": 3, "三年以上": 5}).astype(float)
    out["balconies"] = pd.to_numeric(col("陽台").str.extract(r"(\d+)陽台")[0], errors="coerce")
    out["title_ping"] = area("權狀坪數")
    out["registered"] = has("產權登記", "已辦")
    out["women_only"] = has("性別", "限女")
    out["men_only"] = has("性別", "限男")
    out["gas_stove"] = has("開伙", "瓦斯")
    out["taipower_bill"] = has("電費", "臺電")
    out["split_bill"] = has("電費", "平分")
    return out


def make_features(df, districts):
    """未知值留 NaN（XGBoost 可直接處理，其他模型由前處理補中位數）。缺少的欄位視為未知。"""
    get = lambda c: pd.to_numeric(df[c], errors="coerce") if c in df else pd.Series(np.nan, df.index)
    x = pd.DataFrame({c: get(c) for c in NUMERIC + FLAGS}, index=df.index).astype(float)
    for c in ("bedrooms", "baths"):
        x[c] = x[c].where(x[c] <= 20)       # 有人把衛浴填成 114 間
    x["log_ping"] = np.log(x["ping"])
    x["log_walk"] = np.log1p(x["walk_m"])
    x["floor_ratio"] = x["floor_no"] / x["total_floor"]
    x["near_metro"] = x["metro_distance_m"].notna().astype(float)
    x["window_mentioned"] = x["has_window"].notna().astype(float)
    text = lambda c: df[c].fillna("") if c in df else pd.Series("", df.index)
    words = text("title") + " " + text("description")
    for name, pattern in WORDS.items():
        x[f"text_{name}"] = words.str.contains(pattern).astype(float)
    for name, pattern in CONDITIONS.items():
        x[f"has_text_{name}"] = words.str.contains(pattern).astype(float)
    everything = words + " " + text("tags") + " " + text("equipment")
    for name, pattern in SERVICES.items():
        x[f"service_{name}"] = everything.str.contains(pattern).astype(float)
    x = x.join(page_details(df))
    x["building_ratio"] = x["building_ping"] / x["ping"]
    for name, (lat, lng) in HUBS.items():
        x[f"km_{name}"] = np.hypot((x["lat"] - lat) * 111, (x["lng"] - lng) * 100.8)
    x["km_nearest_hub"] = x[[f"km_{name}" for name in HUBS]].min(axis=1)
    x["description_length"] = np.log1p(text("description").str.len())
    x["title_length"] = text("title").str.len()
    x["equipment_count"] = text("equipment").str.count(r"[、,\s]")
    x["tag_count"] = text("tags").str.count(r"[、,\s]")
    x["bedrooms_per_ping"] = x["bedrooms"] / x["ping"]
    x["photos"] = text("images").str.count("http")
    x["by_agent"] = (text("poster_type") == "仲介").astype(float)
    x["log_management"] = np.log1p(get("management_monthly"))
    x["min_lease_months"] = get("min_lease_months")
    x = x.copy()      # 重新整理記憶體，避免 pandas 對逐欄新增發出警告
    for name, values, col in (("kind", KINDS, "kind"), ("bld", BUILDINGS, "building_type"),
                              ("dist", districts, "district")):
        for v in values:
            x[f"{name}_{v}"] = (df[col] == v).astype(float) if col in df else 0.0
    return x
