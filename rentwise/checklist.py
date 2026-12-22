"""看房檢查清單：房東通常不會寫、要到現場才知道的事，依房源調整。

避雷分析看的是「房東寫了什麼」，這裡是「到現場要做什麼」，所以不影響風險分數。
build(fields, report) 回傳依看房動線排好的區塊；代號固定，App 可以用它記住勾選狀態。
"""

import re
from dataclasses import dataclass
from hashlib import sha1

from rentwise import risk, social_housing

PLACES = ["這間要特別注意", "浴室", "房間", "公共空間", "安全", "回家路上", "簽約前"]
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
    Item("drain", "浴室", "沖一次馬桶，打開蓮蓬頭和洗手台，看水壓和排水速度。", "堵塞和水壓不足，入住後才發現會很難處理。", must=True),
    Item("hot_water", "浴室", "開熱水等一下，確認水溫穩定。"),
    Item("heater_gas", "浴室", "瓦斯熱水器要裝在室外通風處；裝在室內的，必須是強制排氣型。", "通風不良會一氧化碳中毒。", must=True,
         when=lambda f: heater(f) == "瓦斯"),
    Item("heater_electric", "浴室", "看電熱水器的容量，並把用電算進電費。", "電熱水器比較耗電。", when=lambda f: heater(f) == "電"),
    Item("heater_unknown", "浴室", "分清楚熱水器是瓦斯還是電熱：瓦斯的要裝在室外通風處，電熱的會增加電費。", "瓦斯熱水器通風不良會一氧化碳中毒。",
         must=True, when=lambda f: heater(f) is None),
    Item("bath_air", "浴室", "確認浴室有窗戶，或抽風機會正常運轉。", "洗完澡的濕氣排不掉，容易發霉。"),

    Item("daylight", "房間", "上午 10 點或下午 2 點左右去看，關燈看採光。", "晚上看房看不出採光。"),
    Item("window", "房間", "把窗戶打開，確認通到戶外，不是對著室內或天井。", must=True, covered=("no_window", "window")),
    Item("damp", "房間", "看牆角、天花板和衣櫃後面有沒有水痕或霉味。", must=True, covered=("leak", "basement")),
    Item("sound", "房間", "敲敲牆面，安靜一下聽隔壁和走廊的聲音。", covered=("thin_wall", "partition")),
    Item("top_floor_heat", "房間", "摸摸天花板和西側的牆，感受室溫。", "頂樓夏天比較熱，冷氣費可能增加。",
         when=lambda f: bool(f.get("floor_no") and f.get("total_floor") and f["floor_no"] >= f["total_floor"] >= 2), covered=("rooftop",)),
    Item("ground_smell", "房間", "聞聞排水孔附近有沒有臭味。", "一樓比較容易有水溝或化糞池的味道。", when=lambda f: f.get("floor_no") == 1),
    Item("appliances", "房間", "冷氣、插座、燈和附的家電都開一次。", "壞掉的東西入住前先講好由誰修。", must=True),
    Item("signal", "房間", "用手機在房間裡測試收訊和網路速度。"),

    Item("shared_bath", "公共空間", "看共用衛浴夠不夠乾淨、幾個人用、有沒有人固定打掃。", must=True, when=kind_in("雅房"), covered=("shared_bath",)),
    Item("shared_fridge", "公共空間", "分清楚冰箱和飲水機是共用還是房內自己的。", when=kind_unknown_or(*SHARED)),
    Item("shared_kitchen", "公共空間", "看廚房乾不乾淨、有沒有使用公約。", "共用廚房最容易起爭執。",
         when=lambda f: kind_unknown_or(*SHARED)(f) and f.get("can_cook") != 0),
    Item("laundry", "公共空間", "找到洗衣機和晾衣服的地方，確認衣服曬得乾。", covered=("shared_washer",)),
    Item("parking", "公共空間", "看機車停哪裡、有沒有監視器、要不要另外付費。"),
    Item("housemates", "公共空間", "留意同層住了幾個人，以及房東是否同住。", "會影響生活作息和自由度。", when=kind_unknown_or(*SHARED)),

    Item("exits", "安全", "走一次逃生路線，確認至少有兩個方向可以離開。", must=True, covered=("basement",)),
    Item("stairs_clear", "安全", "打開安全門，看樓梯間有沒有堆雜物。", "失火時不能搭電梯，樓梯堵住就出不去。", must=True),
    Item("extinguisher", "安全", "找到滅火器的位置和有效期限，房內要有住宅用火災警報器。"),
    Item("locks", "安全", "試鎖大門和房門，入住後換鎖芯的事先談好。", "前房客可能還有鑰匙。", must=True),
    Item("cameras", "安全", "看大門和樓梯間有沒有監視器。"),
    Item("bed_beam", "安全", "看床的上方有沒有樑、吊燈或高櫃，能不能移開。", "地震時比較安全。"),

    Item("night_walk", "回家路上", "晚上從車站走回來一次，看路燈和沿路還開著的店。", must=True),
    Item("food", "回家路上", "看附近有沒有超商和吃飯的地方。"),
    Item("garbage", "回家路上", "確認垃圾怎麼丟：有沒有代收，或垃圾車幾點來。", when=unless(says(r"垃圾[^\n,。]{0,3}(?:代收|處理|集中)|代收垃圾"))),

    Item("social_rules", "簽約前", "看房前先核對社會住宅的承租資格，並準備所得、財產和戶籍證明。", "不符合資格就不能承租。", must=True,
         when=lambda f: f.get("social_housing") == social_housing.CONFIRMED),
    Item("social_maybe", "簽約前", "看房前先弄清楚這間是不是一定要符合社會住宅資格。", "刊登內容提到社會住宅，但沒有寫清楚。", must=True,
         when=lambda f: f.get("social_housing") == social_housing.POSSIBLE),
    Item("identity", "簽約前", "核對出租人的身分證件，以及權狀或授權文件。", "避免遇到假房東。", must=True, covered=("prepay", "too_cheap")),
    Item("photos", "簽約前", "交屋時把牆面、地板和家電拍照存證。", "退租時才不會為了押金爭執。", must=True),
    Item("deposit_terms", "簽約前", "押金金額和退還時間要寫進租約，最多 2 個月。", covered=("deposit",)),
    Item("exit_terms", "簽約前", "看清楚提前退租的通知期限和賠償金額。", covered=("penalty", "lease", "long_lease")),
    Item("pay_method", "簽約前", "月繳、季繳還是一次付清，要寫進租約。", covered=("lump_sum",)),
    Item("house_rules", "簽約前", "訪客過夜、抽菸、收包裹、牆面能不能貼東西，先看清楚規定。"),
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
