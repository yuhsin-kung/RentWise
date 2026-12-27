"""看房檢查清單：房東通常不會寫、要到現場才知道的事，依房源調整。

避雷分析看的是「房東寫了什麼」，這裡是「到現場要做什麼」，所以不影響風險分數。
build(fields, report) 回傳依看房動線排好的區塊；代號固定，App 可以用它記住勾選狀態。
"""

import re
from dataclasses import dataclass
from hashlib import sha1

from rentwise import risk, social_housing

PLACES = ["看房確認重點", "浴室", "房間", "公共空間", "安全", "返家路線", "簽約前"]
SHARED = ("雅房", "分租套房")       # 會和別人共用空間


@dataclass
class Item:
    key: str
    place: str
    text: str
    why: str = ""
    must: bool = False              # 時間不夠時至少要看的
    when: object = None             # 函式：這間房需不需要列。None = 都列
    covered: tuple = ()             # 避雷分析已提到同一件事就不重複


def text_of(f):
    return risk.normalize(f"{f.get('title') or ''}\n{f.get('description') or ''}")


def heater(f):
    """描述寫明的熱水器種類：電、瓦斯，或 None（未知）。兩種都提到也當未知。"""
    text = text_of(f)
    electric = bool(re.search(r"電熱水[器爐]|電能熱水", text))
    gas = bool(re.search(r"(?:瓦斯|天然氣)熱水", text))
    return None if electric == gas else ("電" if electric else "瓦斯")


kind_in = lambda *kinds: lambda f: f.get("kind") in kinds
kind_unknown_or = lambda *kinds: lambda f: f.get("kind") in (None, "", *kinds)
says = lambda pattern: lambda f: bool(re.search(pattern, text_of(f)))
unless = lambda test: lambda f: not test(f)

ITEMS = [
    Item("drain", "浴室", "試著沖馬桶，並打開蓮蓬頭與洗手台水龍頭，觀察水壓和排水速度。", "入住前確認水壓及排水狀況，方便及早安排維修。", must=True),
    Item("hot_water", "浴室", "開熱水等一下，確認水溫穩定。"),
    Item("heater_gas", "浴室", "瓦斯熱水器要裝在室外通風處；裝在室內的，必須是強制排氣型。", "通風不良可能造成一氧化碳中毒。", must=True,
         when=lambda f: heater(f) == "瓦斯"),
    Item("heater_electric", "浴室", "看電熱水器的容量，並把用電算進電費。", "使用電熱水器可能增加用電量。", when=lambda f: heater(f) == "電"),
    Item("heater_unknown", "浴室", "分清楚熱水器是瓦斯還是電熱：瓦斯的要裝在室外通風處，電熱的會增加電費。", "瓦斯熱水器若通風不良，可能造成一氧化碳中毒。",
         must=True, when=lambda f: heater(f) is None),
    Item("bath_air", "浴室", "確認浴室是否有窗戶，或抽風機能否正常運轉。", "洗完澡的濕氣排不掉，容易發霉。"),

    Item("daylight", "房間", "可在上午 10 點或下午 2 點左右看房，關燈觀察自然採光。", "夜間較難判斷白天的採光情況。"),
    Item("window", "房間", "把窗戶打開，確認通到戶外，不是對著室內或天井。", must=True, covered=("no_window", "window")),
    Item("damp", "房間", "看牆角、天花板和衣櫃後面有沒有水痕或霉味。", must=True, covered=("leak", "basement")),
    Item("sound", "房間", "可輕敲牆面，並留意隔壁與走廊的聲音是否清晰可聞。", covered=("thin_wall", "partition")),
    Item("top_floor_heat", "房間", "留意靠近西側牆面的位置是否較悶熱。", "頂樓夏天比較熱，冷氣費可能增加。",
         when=lambda f: bool(f.get("floor_no") and f.get("total_floor") and f["floor_no"] >= f["total_floor"] >= 2), covered=("rooftop",)),
    Item("ground_smell", "房間", "留意排水孔附近是否有異味。", "一樓可能較容易受到排水系統異味影響。", when=lambda f: f.get("floor_no") == 1),
    Item("appliances", "房間", "逐一測試冷氣、插座、照明及其他附設家電。", "若有設備故障，建議入住前先確認由誰負責維修。", must=True),
    Item("signal", "房間", "用手機在房間裡測試收訊和網路速度。"),

    Item("shared_bath", "公共空間", "留意共用衛浴的清潔狀況，並詢問使用人數及打掃安排。", must=True, when=kind_in("雅房"), covered=("shared_bath",)),
    Item("shared_fridge", "公共空間", "確認冰箱與飲水機是房內專用或與他人共用。", when=kind_unknown_or(*SHARED)),
    Item("shared_kitchen", "公共空間", "查看廚房的清潔狀況，並詢問使用規定。", "事先約定清潔分工與使用方式，有助於減少合住時的摩擦。",
         when=lambda f: kind_unknown_or(*SHARED)(f) and f.get("can_cook") != 0),
    Item("laundry", "公共空間", "查看洗衣及晾衣空間，留意通風與日照是否充足。", covered=("shared_washer",)),
    Item("parking", "公共空間", "確認機車停放位置、監視器設置情況及是否另收停車費。"),
    Item("housemates", "公共空間", "留意同層住了幾個人，以及房東是否同住。", "合住安排可能影響作息與隱私。", when=kind_unknown_or(*SHARED)),

    Item("exits", "安全", "實際走訪逃生路線，確認至少有兩個疏散方向。", must=True, covered=("basement",)),
    Item("stairs_clear", "安全", "開啟安全門，確認樓梯間是否堆放雜物。", "火災時請勿搭乘電梯，樓梯間應保持暢通。", must=True),
    Item("extinguisher", "安全", "確認滅火器的位置及有效期限，並檢查房內是否裝設住宅用火災警報器。"),
    Item("locks", "安全", "測試大門及房門的門鎖，並先與房東確認入住後能否更換鎖芯。", "前任房客可能仍持有鑰匙。", must=True),
    Item("cameras", "安全", "確認大門及樓梯間是否設有監視器。"),
    Item("bed_beam", "安全", "留意床位上方的樑和吊燈，以及附近的高櫃，確認能否調整床位。", "可降低地震時物品掉落或家具傾倒造成的風險。"),

    Item("night_walk", "返家路線", "可在晚間走一次從車站返家的路線，觀察沿途照明與店家營業情況。", must=True),
    Item("food", "返家路線", "留意附近是否有便利商店和餐飲選擇。"),
    Item("garbage", "返家路線", "確認是否有垃圾代收服務，或查詢垃圾車的停靠時間。", when=lambda f: not risk.trash_pickup(text_of(f))),

    Item("social_rules", "簽約前", "看房前先核對社會住宅的承租資格，並準備所得、財產和戶籍證明。", "須符合資格方可承租。", must=True,
         when=lambda f: f.get("social_housing") == social_housing.CONFIRMED),
    Item("social_maybe", "簽約前", "建議看房前先確認是否須符合社會住宅的承租資格。", "刊登內容提到社會住宅，但未詳列承租條件。", must=True,
         when=lambda f: f.get("social_housing") == social_housing.POSSIBLE),
    Item("identity", "簽約前", "核對出租人的身分證件，以及權狀或授權文件。", "有助於確認對方是否有權出租房屋。", must=True, covered=("prepay", "too_cheap")),
    Item("photos", "簽約前", "交屋時請拍照記錄牆面、地板及家電的狀況。", "方便退租時核對屋況，減少押金爭議。", must=True),
    Item("deposit_terms", "簽約前", "押金上限為 2 個月租金，建議在租約中註明金額及退還時間。", covered=("deposit",)),
    Item("exit_terms", "簽約前", "確認提前退租的通知期限及賠償金額。", covered=("penalty", "lease", "long_lease")),
    Item("pay_method", "簽約前", "建議在租約中註明租金是月繳、季繳或一次付清。", covered=("lump_sum",)),
    Item("house_rules", "簽約前", "確認訪客留宿、吸菸、包裹代收及牆面張貼的相關規定。"),
    Item("pet_terms", "簽約前", "可養的寵物種類、清潔費和違約金要寫進租約。", when=lambda f: f.get("can_pet") == 1, covered=("pet_conflict",)),
]


def build(fields=None, report=None):
    """回傳 [{place, items: [{key, text, why, must}]}]，沒有項目的區塊不列。

    fields：同 app.db 的 listings；沒給就是通用清單。report：避雷分析結果，其中的注意事項會放在最前面。
    """
    f = {k: None if v != v else v for k, v in dict(fields or {}).items()}    # NaN = 未知
    tips = report.tips if report else []
    # 只有真的列在最前面的注意事項才算提過；被數量上限擠掉的，通用項目要留著
    mentioned = {x.key for x in report.findings + report.missing if x.tip in tips} if report else set()
    rows = [{"key": f"tip_{sha1(t.encode()).hexdigest()[:8]}", "place": PLACES[0], "text": t, "why": "", "must": True} for t in tips]
    for x in ITEMS:
        if (x.when is None or x.when(f)) and not mentioned & set(x.covered):
            rows.append({"key": x.key, "place": x.place, "text": x.text, "why": x.why, "must": x.must})
    groups = [(p, [{k: v for k, v in r.items() if k != "place"} for r in rows if r["place"] == p]) for p in PLACES]
    return [{"place": p, "items": items} for p, items in groups if items]
