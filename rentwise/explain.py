"""價格原因：把模型的預估拆成使用者看得懂的幾類，和「同區同房型的平均」比較。

這是模型學到的關聯，不是因果：例如「有電梯」的加分，也包含電梯大樓通常比較新。
"""

import numpy as np
import pandas as pd

from rentwise import location
from rentwise.predict import model_input

GROUPS = {
    "坪數與格局": ["ping", "log_ping", "bedrooms", "baths", "building_ping", "building_ratio", "special_layout", "text_duplex", "title_ping",
              "bedrooms_per_ping"],
    "捷運距離": ["metro_distance_m", "near_metro", "walk_m", "log_walk"],
    "地段": ["lat", "lng", "km_*", "dist_*"],
    "建築與樓層": ["bld_*", "has_elevator", "floor_no", "total_floor", "floor_ratio", "is_rooftop_addition", "is_basement",
              "age_years", "text_new_building", "residential_use", "has_window", "window_mentioned", "text_view", "text_terrace", "wall_*",
              "service_wood_wall", "service_brick_wall", "registered", "has_text_metro_joint", "has_text_top_floor"],
    "裝潢與設備": ["decoration", "decorated_*", "text_renovated", "text_luxury", "text_dry_bath", "has_ac", "has_fridge", "has_washer",
              "has_heater", "has_bed", "has_wardrobe", "has_tv", "has_sofa", "has_internet", "has_gas", "has_balcony", "service_own_washer",
              "service_shared_washer", "service_own_balcony", "service_kitchen", "service_bidet", "service_inverter", "service_cable",
              "decoration_age", "balconies", "gas_stove", "equipment_count", "has_text_unfurnished", "has_text_smart_lock", "has_text_dishwasher",
              "has_text_dryer", "has_text_bathtub", "has_text_storage", "has_text_first_rental"],
    "管理與服務": ["log_management", "includes_management", "service_guard", "service_trash", "service_parcel", "service_facilities",
              "text_serviced"],
    "包含的費用與車位": ["includes_water", "includes_internet", "includes_parking", "text_bills_included", "text_parking", "flat_parking", "machine_parking",
                 "parking_extra", "taipower_bill", "split_bill"],
    "租屋條件": ["can_cook", "can_pet", "female_only", "any_gender", "students_ok", "families_ok", "min_lease_months", "text_short_term",
             "service_short_term_ok", "text_subsidy", "text_taxable", "service_social_housing", "service_coliving",
             "women_only", "men_only", "has_text_office_ok"],
    "刊登方式": ["description_length", "photos", "by_agent", "service_owner", "text_budget", "text_student", "text_clue",
             "title_length", "tag_count", "has_text_university"],
    "房型": ["kind_*"],
}
# 房型和比較對象相同，刊登方式對租客沒有意義，都不當成原因顯示
SHOWN = {"捷運距離": "與捷運站的距離"}        # 畫面上的名稱。左邊的名稱已存進模型檔，改了要重新訓練
HIDDEN = {"房型", "刊登方式"}
MIN_PEERS = 30
MIN_EFFECT = .02     # 影響不到 2% 的不顯示


def group_of(column):
    for name, members in GROUPS.items():
        if any(column == m or (m.endswith("*") and column.startswith(m[:-1])) for m in members):
            return name
    raise KeyError(f"特徵 {column} 還沒有歸類，請加到 explain.GROUPS")


def contributions(model, x):
    """每間房源、每一類條件對「租金取對數」的貢獻。只有 XGBoost 能這樣拆，其他模型回傳 None。"""
    if not hasattr(model, "get_booster"):
        return None
    import xgboost as xgb
    parts = model.get_booster().predict(xgb.DMatrix(x), pred_contribs=True)[:, :-1]
    return pd.DataFrame(parts, index=x.index, columns=x.columns).T.groupby(group_of).sum().T


def peer_averages(model, x, df):
    """各房型、各區的平均貢獻，訓練時算好存進模型檔，App 就不必再讀整個資料庫。"""
    parts = contributions(model, x)
    if parts is None:
        return {}
    out = {}
    for keys in (["kind"], ["kind", "district"]):
        for key, rows in parts.groupby([df[k] for k in keys]):
            if len(rows) >= MIN_PEERS:
                out[key] = rows.mean().to_dict()
    return out


def _known(row, key):
    value = row.get(key)
    return None if value is None or value != value or value == "" else value


def _facts(group, row, up=True):
    """用房源自己的資料說明這一類，讓使用者能核對。推高時列有的，拉低時列沒有的。"""
    k = lambda key: _known(row, key)
    if group == "坪數與格局":
        return "、".join(x for x in (f"{k('ping'):g} 坪" if k("ping") else "", k("layout") or "") if x)
    if group == "捷運距離":
        if k("walk_m"):
            return f"步行至{k('walk_station')}站約 {max(1, round(k('walk_m') / 80))} 分鐘"
        return f"{location.WRONG if k('misplaced') else '缺少位置資訊'}，無法估算"
    if group == "地段":
        return "".join(x for x in (k("district"), k("road")) if x)
    if group == "建築與樓層":
        lift = {1: "有電梯", 0: "無電梯"}.get(k("has_elevator"), "")
        floor = f"{k('floor')}／共 {int(k('total_floor'))} 樓" if k("floor") and k("total_floor") else ""
        age = f"屋齡 {k('age_years'):g} 年" if k("age_years") is not None else "屋齡未提供"
        return "、".join(x for x in (k("building_type"), lift, floor, age) if x)
    names = {"裝潢與設備": (("has_ac", "冷氣"), ("has_fridge", "冰箱"), ("has_washer", "洗衣機"), ("has_bed", "床"), ("has_balcony", "陽台"),
                       ("has_gas", "天然瓦斯")),
             "包含的費用與車位": (("includes_water", "含水費"), ("includes_internet", "含網路"), ("includes_parking", "含車位"))}
    if group in names:
        have = [n for c, n in names[group] if k(c) == 1]
        lack = [n for c, n in names[group] if k(c) == 0]
        if up or not lack:
            return "有" + "、".join(have) if have and group == "裝潢與設備" else "、".join(have)
        return "未列出" + "、".join(n.removeprefix("含") for n in lack)
    if group == "管理與服務":
        if k("management_monthly"):
            return f"管理費每月 {int(k('management_monthly')):,} 元"
        return "租金含管理費" if k("includes_management") == 1 else "未單獨列出管理費" if k("management_monthly") is None else "不收管理費"
    if group == "租屋條件":
        pairs = (("can_cook", "可開伙", "不可開伙"), ("can_pet", "可養寵物", "不可養寵物"))
        return "、".join(yes if k(c) == 1 else no for c, yes, no in pairs if k(c) is not None)
    return ""


def price_reasons(bundle, listing, limit=5):
    """回傳 (比較對象, 原因列表)。每個原因：類別、影響（+0.08 = 推高約 8%）、方向、依據。"""
    row = dict(listing)
    averages = bundle.get("peer_averages") or {}
    kind, district = row.get("kind"), row.get("district")
    base, peers = averages.get((kind, district)), f"{district}的{kind}"
    if base is None:
        base, peers = averages.get((kind,)), f"雙北的{kind}"
    if base is None or district not in bundle["districts"] or _known(row, "ping") is None:
        return None, []
    x = model_input(bundle, pd.DataFrame([row]))
    parts = contributions(bundle["model"], x).iloc[0]
    out = []
    for group, value in parts.items():
        effect = float(np.expm1(value - base[group]))
        if group not in HIDDEN and abs(effect) >= MIN_EFFECT:
            out.append({"類別": group, "影響": round(effect, 3), "方向": "推高" if effect > 0 else "拉低", "依據": _facts(group, row, effect > 0)})
    return peers, sorted(out, key=lambda r: -abs(r["影響"]))[:limit]


def reason_text(reason):
    facts = f"（{reason['依據']}）" if reason["依據"] else ""
    return f"{reason['類別']}{facts}：{reason['方向']}預估約 {abs(reason['影響']) * 100:.0f}%"
