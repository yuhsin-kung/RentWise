"""幫你選的畫面：一次問一題，最後拉比重看排名。畫面和排序在 assets/match，這裡準備資料。"""

import numpy as np
import streamlit as st

from rentwise import advise, predict, recommend, store, subsidy, transit, ui
from rentwise.paths import ROOT
from rentwise.social_housing import remind

FOLDER = ROOT / "assets" / "match"
LOW, HIGH, STEP = 3000, 40_000, 500       # 預算滑桿
WITHIN = 40                                # 選了學校，只看通勤幾分鐘內的
AID = "可租補"
NEEDS = {AID: "可申請租補", **{x: x for x in ("可開伙", "可養寵物", "有電梯", "有陽台", "有洗衣機", "有對外窗")}}       # 畫面上的字 → store.WANTS
CHOICES = [*NEEDS, *store.KINDS]
NAMES = ["省錢", "通勤近", "空間大", "設備齊", "少踩雷"]        # 五項比重在畫面上的名字，和 match.js 一樣
HOW = {"步行": "走路", "捷運": "搭捷運"}


def read_weights(text):
    """網址上的比重，例如 35-25-15-10-15。不對就回傳 None。"""
    parts = (text or "").split("-")
    if len(parts) != len(advise.WEIGHTS) or not all(x.isascii() and x.isdecimal() and len(x) < 4 for x in parts):
        return None
    values = [int(x) for x in parts]
    return values if 0 < sum(values) <= 100 and all(x % 5 == 0 for x in values) else None


def read_set(text):
    """使用者自己拉過哪幾項，例如 1-0。拉過的不會再自動變動。"""
    return [i for i in range(len(advise.WEIGHTS)) if str(i) in (text or "").split("-")]


def read_budget(text):
    try:
        value = float(text)
        return min(HIGH, max(LOW, round(value / STEP) * STEP))
    except (TypeError, ValueError, OverflowError):
        return advise.BUDGET


def clean(sent):
    """瀏覽器傳回來的選擇，逐項檢查過才用。"""
    sent = sent if isinstance(sent, dict) else {}
    place, only, weights = sent.get("place"), sent.get("only"), sent.get("weights")
    done = sent.get("set")
    return {"place": place if place in transit.places() else "", "budget": read_budget(sent.get("budget")),
            "only": [x for x in CHOICES if isinstance(only, list) and x in only],
            "weights": read_weights("-".join(str(x) for x in weights)) if isinstance(weights, list) else None,
            "set": read_set("-".join(str(x) for x in done)) if isinstance(done, list) else []}


def eligible(df, bands, place, only):
    """不看預算，符合學校和條件的房源。"""
    pool = recommend.distinct(recommend.eligible(df, bands))
    return pool[store.match(pool, kinds=[x for x in only if x not in NEEDS], wants=[NEEDS[x] for x in only if x in NEEDS], within=WITHIN if place else None)]


def why(f, place):
    """卡片上最大的一句：到學校多久；沒選學校就是到捷運站多久。"""
    if place and f.get("commute") is not None:
        return f"{HOW.get(f['commute_how'], '公車或騎車')} {f['commute']:.0f} 分鐘到{f['commute_to'].removesuffix('外雙溪校區')}"
    return ui.walk_text(f)


def misses(f, score, place):
    """這間還差哪裡：分數偏低的項目，和刊登沒寫清楚的。條件都符合才會進名單，所以這裡只列要取捨的。"""
    words = {"近捷運": "通勤較久" if place else "離捷運較遠", "空間": "空間較小", "設備": "列出的設備較少"}
    out = [text for key, text in words.items() if score[key] < advise.WEAK]
    status = f.get("subsidy") or subsidy.UNKNOWN
    out += ["刊登未提及租補"] if status == subsidy.UNKNOWN else ["租補待確認"] if status in (subsidy.MIXED, subsidy.ASK) else ["刊登註明不接受租補或資格待確認"] if status != subsidy.YES else []
    out += [social] if (social := remind(f.get("social_housing"))) else []
    return out + ([f"未列出{f['monthly_silent']}"] if f.get("monthly_silent") else [])


def describe(line, score, place, bands, only=()):
    f = store.record(line)
    rating = predict.rate(f["rent"], f["predicted_rent"], f["kind"], bands, f["social_housing"])
    ping = f"{f['ping']:.0f} 坪" if f["ping"] else "坪數未提供"
    spend = f"{'每人' if f['people'] > 1 else ''}每月總支出約 {score['cost']:,.0f} 元" if f.get("people") else ""          # 改過費用設定才寫，不然月租和預算會對不起來
    return {"id": int(f["id"]), "rent": int(f["rent"]), "cost": float(score["cost"]), "spend": spend, "scores": [int(score[k]) for k in advise.WEIGHTS], "why": why(f, place),
            "what": "，".join([f"{f['district']}{f['kind']}", ping] + [x for x in only if x in NEEDS and x != AID]), "miss": "、".join(misses(f, score, place)), "tags": ui.tags(f, rating, int(score["warnings"])), "photo": store.photos(f, "1000x")[0]}


def prepare(df, bands, place, budget, only, aid=False, homes=True):
    """給畫面的資料。homes=False 時只數各種預算有幾間，還沒走到最後一題用不到名單。"""
    pool = eligible(df, bands, place, only)
    cost = (pool["monthly"] - (pool["monthly_grant"] if aid else 0)).to_numpy()
    out = {"counts": np.searchsorted(np.sort(cost), np.arange(LOW, HIGH + 1, STEP), side="right").tolist(), "homes": None, "none": "", "total": 0}
    if not homes:
        return out, None
    found = pool[cost <= budget]
    out["total"] = len(found)
    if found.empty:
        out["homes"] = []
        out["none"] = f"符合其他條件的房源，每月總支出最少約 {cost.min():,.0f} 元。" if len(cost) else "可以換一個地點，或減少必要條件。"
        return out, None
    scores = recommend.contenders(recommend.scored(found, budget, aid))
    out["homes"] = [describe(found.loc[i], score, place, bands, only) for i, score in scores.iterrows()]
    return out, scores


@st.cache_resource(show_spinner=False)
def component(changed):
    read = lambda name: (FOLDER / name).read_text(encoding="utf-8")
    return st.components.v2.component("match_quiz", html='<div class="quiz"></div>', css=read("match.css"), js=read("match.js"), isolate_styles=False)


def show(data, on_change):
    changed = max(x.stat().st_mtime for x in FOLDER.iterdir())
    fixed = {"schools": list(transit.SCHOOLS), "popular": transit.popular(), "lines": transit.lines(), "choices": {"一定要有": list(NEEDS), "房型": store.KINDS},
             "range": {"low": LOW, "high": HIGH, "step": STEP}, "within": WITHIN}
    component(changed)(data={**fixed, **data}, key="quiz", height="content", on_act_change=on_change)
