"""租屋避雷：規則分析（不連網、不用金鑰）。

analyze(description, title, fields) 可分析系統內的房源；只給 description 就是「自行貼上」模式。

每一項都附原文或欄位依據，並分成三種可信度：
    明確提及：原文或 591 欄位直接寫出
    可能存在：由文字推測，需要確認
    尚未提供：重要但沒寫

法規依據：內政部《住宅租賃定型化契約應記載及不得記載事項》114 年 4 月 18 日修正
https://glrs.moi.gov.tw/LawContent.aspx?id=GL000907
"""

import re
import unicodedata
from dataclasses import asdict, dataclass, field
from functools import lru_cache

from rentwise.clean import cn_number, fee_is_free, fee_months, kind_mismatch, parse_service_fee
from rentwise.crawl_591 import mask

SURE, MAYBE, MISSING = "明確提及", "可能存在", "尚未提供"
HIGH, MID, LOW, INFO = 3, 2, 1, 0      # INFO：依個人需求，不算缺點
SEVERITY = {HIGH: "高", MID: "中", LOW: "低", INFO: "依需求"}
PENALTY = {HIGH: 22, MID: 9, LOW: 3, INFO: 0}
LAW_URL = "https://glrs.moi.gov.tw/LawContent.aspx?id=GL000907"

LAW = {
    "electric": "以度數計費時，每度不得超過電費單的「當期每度平均電價」。",
    "public_electric": "公共電費若沒有向台電申請分攤併入電費單，房東不得額外收取。",
    "deposit": "押金最高不得超過 2 個月租金。",
    "household": "租約不得限制房客遷入戶籍。",
    "tax": "租約不得限制房客申報租金支出。",
    "subsidy": "租約不得限制房客申請租金補貼。",
}


@dataclass
class Finding:
    key: str
    category: str
    title: str
    level: str
    severity: int
    quote: str = ""          # 原文依據
    source: str = "描述"      # 描述、591 欄位、系統比對、AI
    note: str = ""           # 為什麼要注意
    law: str = ""            # 相關規定
    tip: str = ""            # 注意事項：看房或簽約時要做的事


@dataclass
class Report:
    findings: list = field(default_factory=list)
    positives: list = field(default_factory=list)   # [(優點, 原文)]
    missing: list = field(default_factory=list)
    tips: list = field(default_factory=list)
    score: int = 100                                # 居住風險表現，越高越好
    summary: str = ""
    engine: str = "規則分析"

    def to_dict(self):
        return asdict(self)


# ---------- 文字處理 ----------

BOILERPLATE = re.compile(r"^附近有[^\n]*(?:便利商店|傳統市場|百貨公司|公園綠地|學校|醫療機構|夜市)[^\n]*$", re.M)
# 千分位的逗號（1,600）不算斷句
CLAUSE = re.compile(r"(?:[^\n,。;!?、|/✓✔✅❌⭕🚫★☆◆●•▪◎※]|(?<=\d),(?=\d{3}))+")
# 出現在關鍵字前面，代表房東在否認
DENY = re.compile(r"(?:非|不是|並非|絕非|絕無|沒有|沒|無|免|不用|不必|不需|零)[^,，。\n]{0,3}$")
BAN = r"(?:不可以?|不能|不得|禁止|嚴禁|禁|無法|謝絕|不提供|不開放|不接受|恕不|請勿|勿)"
# 禁止詞和對象之間不能跨到另一件事，例如「禁菸⭕寵物可貓」「禁寵可報稅」
GAP = r"[^\n,。、/|⭕✅✓可菸煙]"


@lru_cache(maxsize=8)          # 算一間的費用會連續用到同一段文字好幾次
def normalize(text):
    text = unicodedata.normalize("NFKC", text or "").replace("\ufe0f", "").replace("\u20e3", "")
    return BOILERPLATE.sub("", mask(text)).strip()


def clause_at(text, start, end):
    """取出命中處所在的整個短句，當作給使用者看的原文。"""
    for m in CLAUSE.finditer(text):
        if m.start() <= start < m.end():
            stop = max(m.end(), end)
            quote = text[m.start():stop].strip(" .:-~#")
            if len(quote) > 60:
                quote = text[max(m.start(), start - 20):min(stop, end + 25)].strip()
            return quote
    return text[start:end]


def search(text, pattern, unless=None, deny=True, context=0):
    """找第一個沒有被否認的命中，回傳原文短句。context：排除詞另外往前後多看幾個字。"""
    for m in re.finditer(pattern, text):
        if deny and DENY.search(text[max(0, m.start() - 8):m.start()]):
            continue
        quote = clause_at(text, m.start(), m.end())
        around = text[max(0, m.start() - context):m.end() + context] if context else ""
        if unless and re.search(unless, quote + "\n" + around):
            continue
        return quote
    return None


# 租金補貼：能不能申請。subsidy.py 也用同一套
NO_SUBSIDY = (BAN + GAP + r"{0,5}(?:租補|租[屋賃]補助|租金補貼|租金補助|租屋補貼|補助)|無租補|(?<!可)(?:租補|租屋補助|租金補貼|補助)\s*[:】]\s*(?:不可|不能|不行|無法|禁止|無|否)"
              r"|不租(?:補|[屋金]補[助貼])|沒有?租[屋金]補[助貼]|沒有租補|不符合租補|沒有?辦法[^\n,。]{0,2}(?:租補|補助)"
              r"|(?:不希望|未開放|不申請|不適用|沒有?提供|無提供|不提供)[^\n,。可]{0,8}(?:租補|補助|補貼)|無租屋補助|[❌×✖✗🚫]\s*租補|需要?租補[^\n]{0,8}(?:不適合|繞道)|(?:租補|租屋補助)免問"
              r"|(?:租補|補[助貼])[^\n,。?]{0,6}(?:(?<!會)不會過|過不了|不會通過|無法通過|申請不了|申請不到)|(?:租補|租[屋金]補[助貼])[^\n,。可]{0,3}不行")
NO_SUBSIDY_UNLESS = r"補[助貼]?(?:者(?!不適合)|的好?[租房]客)|不接受短租|若不申請"
SUBSIDY = (r"(?<!不)可(?!能)[^\n,。不]{0,7}(?:租補|補助|補貼|貼補)|歡迎[^\n,。不]{0,4}(?:租補|租[屋金]補[助貼])|不(?:設限|限制?)[^\n,。]{0,2}租補|(?:租補|補助)不限|雙租補"
           r"|(?:租補|租屋補助|租金補貼)\s*:?\s*(?:可(?!參考)|✅|ok|OK)|(?:代辦|協助)[^\n,。]{0,6}(?:租補|租[屋金]補[助貼])"
           r"|[⭕✅☑✔]\s*租補|租補[/、|+ ]?(?:報?稅|入籍|設籍|戶籍|入戶)|補助入籍|(?:報稅|入籍|設籍|戶籍)[/、|+ ]?租補")
SUBSIDY_UNLESS = r"(?:不可|無法|不能|禁)[^\n,。可]{0,4}(?:租補|補助|補貼)|(?:修繕|搬家|電費|裝潢|服務費|冷氣|家具|傢俱)[^\n,。可租]{0,6}補[助貼]|承租領補貼|弱勢者可享"      # 後兩種是社宅的說明文字


# ---------- 垃圾代收 ----------

TRASH = r"垃圾[^\n,。]{0,3}(?:代收|處理|集中)|代收垃圾"
# 「免追垃圾車」是有人代收的好處，先拿掉，才不會被當成要自己追
NO_CHASING = re.compile(r"(?:免|不用|不必|不需要?|無[需須]|毋須|省去|不再)[^\n,。]{0,6}(?:追|倒|丟|等|趕)[^\n,。]{0,3}(?:垃圾車?)?")
NO_TRASH = re.compile(r"自理|自行|(?<!選擇)自己|自丟|自倒|[需要]追|(?:無(?![需須])|沒有?|不提供|未提供|不含)[^\n,。]{0,4}(?:代收(?!包裹|信)|垃圾(?!袋))"
                      r"|代收[^\n,。]{0,2}\s*[:】]?\s*(?:無(?![需須代])|沒有|否|❌)|懶人殿堂|歡迎使用")       # 最後兩個是付費外部服務的廣告


def trash_pickup(text):
    """寫明有垃圾代收或集中處理時回傳原文；「【垃圾代收費】需自行追垃圾車」這種不算。"""
    for m in re.finditer(TRASH, text):
        quote = clause_at(text, m.start(), m.end())
        if not DENY.search(text[max(0, m.start() - 8):m.start()]) and not NO_TRASH.search(NO_CHASING.sub("", quote)):
            return quote
    return None


NO_WINDOW = r"(?:無|沒有?)(?:對外)?窗(?!簾|口)|對內窗|假窗"


# ---------- 描述規則 ----------
# (代號, 分類, 標題, 可信度, 嚴重度, 樣式, 排除, 說明, 法規, 注意事項)

RULES = [
    ("rooftop", "房屋結構", "頂樓加蓋", SURE, HIGH, r"頂樓?加蓋|頂[\"”“]?加|頂層加蓋|頂樓增建", r"上一層|樓上|上面",
     "多屬違建，夏天悶熱，也有消防與拆除風險；115 年起新申請的租金補貼不受理違建。", "",
     "建議確認房屋是否列為違建、是否收到拆除通知，並在租約中約定拆除時的退租與退費方式。"),
    ("rooftop_maybe", "房屋結構", "可能有加蓋或增建", MAYBE, MID, r"加蓋|增建|違建", r"頂樓?加蓋|頂加|頂層加蓋|頂樓增建|車棚|雨遮",
     "增建空間可能不在權狀內。", "", "建議對照房屋權狀，確認承租空間是否在登記範圍內。"),
    ("basement", "房屋結構", "地下室房間", SURE, HIGH, r"地下室?(?:套房|雅房|房間)|半地下", None,
     "通風、採光和逃生都要特別確認。", "", "看房時留意霉味、牆角水痕和通風，並走一次逃生路線。"),
    ("thin_wall", "房屋結構", "木板或輕隔間", SURE, MID, r"木板隔|木隔間|木板間|夾板隔|輕隔間|石膏板隔|矽酸鈣板隔", r"視覺|格櫃",
     "隔音與防火效果可能因隔間材質而異。", "", "看房時可輕敲牆面，並留意是否聽得到隔壁的談話聲。"),
    ("no_window", "居住環境", "沒有對外窗", SURE, HIGH,
     NO_WINDOW + r"|窗戶?(?:是)?(?:對|面)(?:著|向)?(?:天井|走廊|走道|室內)", None,
     "採光與通風可能受限，建議留意室內濕度及逃生動線。", "", "看房時確認通風、霉味和逃生路線。"),
    ("leak", "居住環境", "漏水或壁癌", SURE, HIGH, r"漏水|壁癌|滲水", r"不漏|不怕|保固|協助|把關|調查|防水|防漏|處理好|已修|海砂", "",
     "", "檢查天花板、牆角與窗邊是否有水痕，並在租約中約定漏水時的維修責任。"),
    ("unnatural_death", "居住環境", "提到非自然身故", SURE, HIGH, r"凶宅|兇宅|非自然身故", r"無|非(?:凶|兇)|沒有|不是|保障|把關|調查|警示|保證|排除|過濾|海砂|輻射", "",
     "", "建議簽約前先了解實際情況，並將確認結果記載於租約中。"),
    ("west_sun", "居住環境", "西曬", SURE, LOW, r"西曬", r"不|防|隔絕|避免|無", "夏天下午較熱，冷氣費可能增加。", "",
     "盡量選下午看房，實際感受室溫。"),
    ("noise", "居住環境", "可能有噪音", MAYBE, LOW,
     r"臨大?馬路|大馬路[邊旁]|(?:鄰|臨|近|旁|面)(?:高架|鐵路|鐵道|宮廟|加油站|機場)|(?:樓下|旁邊|隔壁)[^\n,。]{0,4}(?:夜市|酒吧|KTV|餐廳|小吃)", r"安靜|不臨|非臨|不吵|隔音|機場(?:捷運|線)",
     "", "", "可在晚間或假日再訪，了解不同時段的噪音情況。"),
    ("construction", "居住環境", "附近或屋內正在施工", MAYBE, LOW, r"(?:施工|整修|裝修|裝潢)中(?!檔|古)", None, "", "",
     "建議在租約中註明預計完工日，以及延後入住時的處理方式。"),
    ("public_electric", "額外費用", "另收公共電費", SURE, MID, r"(?:公共|公用)(?:用)?電費?[^\n,。]{0,14}(?:\d|分攤|另計|均分)|共用電[^\n,。]{0,8}\d", None,
     "", LAW["public_electric"], "看電費單有沒有列出公共分攤，沒有就不該另外收。"),
    ("ac_electric", "額外費用", "冷氣電費另外計算", SURE, MID, r"冷氣[^\n,。]{0,3}(?:電?費)?(?:另計|另外|單獨計|獨立計)", None,
     "", LAW["electric"], "可請房東提供最近一期電費單，核對每度平均電價和冷氣的收費標準。"),
    ("cleaning", "額外費用", "退租清潔費", SURE, LOW, r"(?:退租|退房|搬離|一次性)[^\n,。]{0,6}清潔費|清潔費[^\n,。]{0,8}(?:一次|退租|簽約)", r"租金(?:已)?包?含",
     "", "", "建議在租約中註明退租清潔費的金額與免收條件。"),
    ("maintenance_fee", "額外費用", "公共維護費或雜費", SURE, LOW, r"(?:公共|公設)(?:維護|清潔|管理)費[^\n,。]{0,8}\d|雜費[^\n,。]{0,6}\d", None, "", "",
     "建議將這筆費用計入每月支出，並在租約中列明涵蓋項目。"),
    ("other_fee", "額外費用", "清潔或代收費用另計", SURE, LOW, r"(?:清潔|代收|公區|公共區域)[^\n。]{0,25}\d{2,5}[^\n。]{0,6}另計", r"退租", "", "",
     "建議先確認是按月收費或一次收取，再分別計入每月或入住時的支出。"),
    ("lump_sum", "租約條件", "可能需一次預付數月租金", MAYBE, MID, r"\d\s*(?:元)?\s*/\s*(?:一)?學期|(?:季|半年|年|學期)繳", r"優惠|折|省|可月繳", "若提前退租，剩餘租金的退還方式可能有爭議。", "",
     "可先詢問能否按月繳租。若須一次付清，建議在租約中約定提前退租的退費方式。"),
    ("shared_washer", "房屋設備", "共用或投幣式洗衣機", SURE, LOW, r"(?:共用|公用|共洗)[^\n,。、]{0,6}洗|洗衣機?[^\n,。、]{0,6}(?:共用|公用|投幣|共洗)|投幣式?洗", r"(?:不|無)(?:用|必|需|須)?[^\n]{0,8}共用", "", "",
     "看房時可留意洗衣機的數量與清潔狀況，若需付費，記得計入每月支出。"),
    ("shared_bath", "房屋設備", "衛浴共用", SURE, LOW, r"(?:共用|公用|共享)[^\n,。]{0,4}(?:衛浴|浴室|廁所|衛生間)|(?:衛浴|浴室|廁所)[^\n,。]{0,3}(?:共用|公用)", r"不(?:用|必|需|須)?[^\n]{0,8}(?:共用|公用)|不必擔心", "", "",
     "看房時留意衛浴的清潔和共用人數。"),
    ("stairs", "房屋設備", "可能沒有電梯", MAYBE, MID, r"爬樓梯|無電梯|沒有?電梯|需?要?爬樓|步行上樓|當運動|(?<!公寓)步梯", r"免爬|不用爬|不必爬|免步梯", "", "",
     "看房時可走一次樓梯，評估搬家及平時提重物是否方便。"),
    ("no_cook", "居住限制", "不能開伙", SURE, INFO, BAN + GAP + r"{0,2}(?:開伙|煮飯|炊煮|炊|烹飪|烹煮)|開伙\s*[:：】]\s*(?:不|禁|無|否|x|X)", r"也沒問題|可簡|簡炊|(?:不用|不必)開伙", "", "",
     "各房源對電鍋、電磁爐的使用規定不同，建議簽約前先確認。"),
    ("no_flame", "居住限制", "不能用明火", SURE, INFO, BAN + GAP + r"{0,3}明火", None, "", "", "各房源對電鍋、電磁爐的使用規定不同，建議簽約前先確認。"),
    ("no_pet", "居住限制", "不能養寵物", SURE, INFO, r"禁養|" + BAN + GAP + r"{0,3}(?:寵|貓|狗|動物)|寵物?\s*[:：】]\s*(?:不|禁|無|否|x|X)", r"(?<!不)可養?[貓狗寵]|僅可|友善|第五間", "", "", ""),
    ("female_only", "居住限制", "限女性", SURE, INFO, r"限女|女性專屬|只租女|女生?專用|僅限女", None, "", "", ""),
    ("male_only", "居住限制", "限男性", SURE, INFO, r"限男(?!女)|只租男|僅限男(?!女)", None, "", "", ""),
    ("one_person", "居住限制", "限一人入住", SURE, INFO, r"限(?:單|一|1)人|限單身|(?:限|僅)[^\n,。]{0,3}(?:一|1)人(?:居?住|入住)", None, "", "", "建議先確認租約對訪客留宿的規定。"),
    ("no_student", "居住限制", "可能要求工作或在職證明", MAYBE, MID, r"限(?:正職|上班族)|(?:需|須|要)有?(?:正當|正職|穩定)[^\n,。]{0,3}(?:職業|工作)|工作證明|在職證明|不租學生", r"學生|警消",
     "學生可能需要家長擔任保證人，或另行協調承租條件。", "", "預約看房時可先詢問是否接受學生承租，以及是否需要保證人。"),
    ("guarantor", "租約條件", "需要保證人", SURE, LOW, r"(?:需|須|要)[^\n,。]{0,4}保證人", None, "", "", "建議在租約中列明保證人的責任範圍，並請保證人在簽署前詳閱。"),
    ("no_subsidy", "契約紅線", "刊登內容註明不可申請租金補貼", SURE, HIGH,
     NO_SUBSIDY, NO_SUBSIDY_UNLESS,
     "", LAW["subsidy"], "建議先以未扣補貼的租金估算支出。若租約限制申請租補，請在簽約前要求刪除該條款。"),
    ("no_tax", "契約紅線", "刊登內容註明不可申報租金支出", SURE, HIGH,
     BAN + r"[^\n,。可]{0,6}(?:報稅|申報|抵稅)|不報稅|報稅\s*[:】]\s*(?:不可|不能|不行|禁止|否)", None, "", LAW["tax"], "若租約限制申報租金支出，請在簽約前要求刪除該條款。"),
    ("no_household", "契約紅線", "刊登內容註明不可遷入戶籍", SURE, HIGH,
     BAN + GAP + r"{0,4}(?:戶籍|設籍|入籍|遷籍)|不(?:入|設|遷)戶?籍|(?:戶籍|設籍|入籍)\s*[:】]\s*(?:不可|不能|不行|禁止|否)", None, "", LAW["household"], "若租約限制遷入戶籍，請在簽約前要求刪除該條款。"),
    # 大多數提到這件事的房東是在提醒小心詐騙，所以排除的說法比要抓的還多
    ("prepay", "租約條件", "要求看房前付款", MAYBE, HIGH,
     r"(?:先|需|須)(?:匯款?|付訂|付定|轉帳)[^\n。]{0,8}(?:才|再|後)[^\n。]{0,5}看|(?:看|賞)[房屋]?(?:之)?前[^\n。]{0,8}(?:匯|轉帳|付|繳)[^\n。]{0,8}(?:款|訂|定|保證金|費|元)"
     r"|(?:匯款|轉帳|(?:付|繳|收)[^\n。,]{0,4}(?:訂金|定金|保證金))[^\n。]{0,6}(?:才|再|後)[^\n。]{0,5}(?:看|賞)[房屋]",
     r"詐騙|勿|切記|小心|不[需用必須要會得接收]|無[需須]|毋須|免[付匯繳先]|別[先付匯]|若有人|如有人|前或|任何",
     "還沒看房就要求付款是常見的詐騙手法。", "", "在實地看房並核對出租人身分與房屋權狀前，請勿付款。"),
    ("penalty", "租約條件", "提到違約金或提前解約", SURE, LOW, r"違約金|提前(?:解約|退租|終止)|(?<![抵磁])扣(?:除)?押金", None, "", "",
     "建議確認提前退租須提前多久通知，以及可能產生的違約金。"),
]

POSITIVES = [
    ("房東表示採光良好", r"採光[^\n,。]{0,4}(?:佳|好|優|棒|讚|明亮|充足|良好)|明亮採光|大面採光"),
    ("有對外窗", r"對外大?窗|採光窗"),
    ("獨立洗衣機", r"獨立?洗(?:衣|脫|曬|晒)?|個人洗衣機|獨洗"),
    ("可以申請租金補貼", SUBSIDY),
    ("可以報稅或遷戶籍", r"(?<!不)可[^\n,。不]{0,3}(?:報稅|入籍|設籍|戶籍)"),
    ("電費依台電帳單計算", r"台水?電[^\n,。]{0,2}(?:計[價費]|帳單|繳費|費率)|臺電|電費?[^\n,。]{0,6}帳單"),
    ("有垃圾代收", TRASH),
    ("免仲介費", r"免(?:收)?(?:仲介|服務)費|不收(?:仲介|服務)費|無仲介費"),
    ("不是頂樓加蓋", r"(?:非|不是|絕非|並非)[^\n,。]{0,2}頂(?:樓|加)"),
    ("不用爬樓梯", r"免爬[樓梯高]*|免步梯|有電梯"),
]


# ---------- 數字 ----------

def electric_price(text):
    """描述中的每度電價，回傳 (價格, 原文)。"""
    patterns = (r"(?:一|1|每|/)\s*度[^\d\n,。]{0,4}(\d{1,2}(?:\.\d+)?)\s*(?:元|塊)?(?!\d|度|樓|月|坪)",
                r"(\d{1,2}(?:\.\d+)?)\s*元?\s*[/／每]?\s*(?:一|1)?度(?!假|過)",
                r"(?:一|每)度(?:電)?([一二三四五六七八九])元")
    for p in patterns:
        for m in re.finditer(p, text):
            value = cn_number(m.group(1)) if m.group(1) in "一二三四五六七八九" else float(m.group(1))
            if 2 <= value <= 15:
                return float(value), clause_at(text, m.start(), m.end())
    return None, None


def deposit_months(text):
    m = re.search(r"押金?[^\n\d一二三四五六兩]{0,5}([一二兩三四五六]|\d)\s*個?月", text)
    if not m:
        return None, None
    n = {"兩": 2}.get(m.group(1)) or (int(m.group(1)) if m.group(1).isdigit() else cn_number(m.group(1)))
    return n, clause_at(text, m.start(), m.end())


def agent_fee(text):
    if fee_is_free(text):
        return None
    if fee_months(text):
        return search(text, r"(?:半|\d|[一兩])\s*個?月(?=[^。]{0,16}(?:服務費|仲介費))|(?:服務費|仲介費)[^\n。]{0,8}月|成交[^\n。]{0,8}月", deny=False)
    return search(text, r"(?<!不)(?<!免)(?<!不會)(?<!不另)(?<!額外)(?:收取|酌收|支付|收)[^\n。]{0,14}(?:服務費|仲介費)|(?:服務費|仲介費)[^\n。]{0,8}(?:半個?月|\d|一個月)")


def service_fee_finding(text, f):
    """仲介服務費：以 591 的固定欄位為準，沒有欄位（屋主、代理人）才看描述。"""
    field, rent = known(f, "service_fee"), known(f, "rent")
    said, free = agent_fee(text), fee_is_free(text)
    tip = "把服務費算進入住初期的準備金，簽約成立才付。"
    source = f"服務費：{field}"
    if field and "不收" in field:
        return said and Finding("agent_fee", "額外費用", "服務費資訊不一致", MAYBE, LOW, said, "系統比對",
                                note="591 欄位標示免服務費，房源描述則提到需收費。", tip="若確認免收服務費，建議在簽約前保留書面紀錄。")
    if field and free:
        return Finding("agent_fee", "額外費用", "服務費資訊不一致", MAYBE, LOW, source, "系統比對",
                       note="591 欄位標示需收服務費，房源描述則註明免收。", tip="建議看房前先確認是否收取服務費，並保留文字紀錄。")
    if not field and not said:
        return None
    amount = parse_service_fee(field, rent, text) if field else (fee_months(text) or 0) * (rent or 0)
    name = f"成交後需支付仲介服務費，約 {amount:,.0f} 元" if amount else "成交後需支付仲介服務費，金額未提供"
    return Finding("agent_fee", "額外費用", name, SURE, LOW, said or source, "描述" if said else "591 欄位",
                   tip=tip if amount else "建議看房前先確認服務費相當於幾個月的租金，並計入入住初期費用。")


# ---------- 主程式 ----------

NOT_WALK_TO_METRO = r"[車騎]|bike|公車|客運|小巴|直達|未來|將來|預[定計]|完工|通車|興建|施工|規劃|萬大線|環狀線?(?:北|南|東)|Y\d站?|民汐|環線北"


def known(fields, key):
    value = fields.get(key)
    return None if value is None or value != value or value == "" else value


def field_findings(f):
    """591 欄位直接寫明的事。"""
    out = []
    add = lambda *a, **k: out.append(Finding(*a, source="591 欄位", **k))
    floor, has_lift = known(f, "floor_no"), known(f, "has_elevator")
    if known(f, "is_rooftop_addition"):
        add("rooftop", "房屋結構", "頂樓加蓋", SURE, HIGH, quote=f"樓層：{f.get('floor')}", note=_rule("rooftop")[7], tip=_rule("rooftop")[9])
    if known(f, "is_basement"):
        add("basement", "房屋結構", "地下室房間", SURE, HIGH, quote=f"樓層：{f.get('floor')}", note=_rule("basement")[7], tip=_rule("basement")[9])
    if has_lift == 0 and floor and floor >= 4:
        add("stairs", "房屋設備", f"無電梯，需走樓梯至 {int(floor)} 樓", SURE, MID, quote=f"電梯：無；樓層：{f.get('floor')}",
            tip="看房時可走一次樓梯，並詢問搬家公司是否依樓層加收費用。")
    if known(f, "can_cook") == 0:
        add("no_cook", "居住限制", "不能開伙", SURE, INFO, quote=f"開伙：{f.get('cooking')}", tip=_rule("no_cook")[9])
    if known(f, "can_pet") == 0:
        add("no_pet", "居住限制", "不能養寵物", SURE, INFO, quote=f"養寵物：{f.get('pets')}")
    lease = known(f, "min_lease_months")
    if lease and lease >= 24:
        add("long_lease", "租約條件", f"最短租期為 {int(lease // 12)} 年", SURE, MID, quote=f"最短租期：{f.get('min_lease')}",
            tip="租期較長，建議在租約中註明提前退租的賠償方式。")
    # 套房、雅房才檢查；整層住家不附家電很常見
    if known(f, "kind") in ("獨立套房", "分租套房", "雅房"):
        lacking = [n for k, n in (("has_ac", "冷氣"), ("has_bed", "床"), ("has_wardrobe", "衣櫃"),
                                  ("has_washer", "洗衣機"), ("has_heater", "熱水器")) if known(f, k) == 0]
        if lacking:
            add("lacking", "房屋設備", "沒有列出：" + "、".join(lacking), MAYBE, MID if len(lacking) >= 3 else LOW,
                quote="提供設備：" + (f.get("equipment") or "未填"), tip="看房時可逐項核對設備，若有缺少，建議在租約中註明由誰補齊。")
    return out


def _rule(key):
    return next(r for r in RULES if r[0] == key)


def conflicts(text, f, title=""):
    """描述和 591 欄位說法不一致。"""
    out = []
    add = lambda key, title, quote, q, sev=MID: out.append(
        Finding(key, "說法不一致", title, MAYBE, sev, quote, "系統比對", "刊登資訊不一致，建議現場確認並將約定寫入租約。", "", q))
    floor = known(f, "floor_no")
    lift = search(text, r"有電梯|免爬樓?梯?(?!高)|電梯(?:大樓|套房|華廈|兩房|三房)", r"無電梯|沒有?電梯", deny=False)
    if lift and known(f, "has_elevator") == 0 and floor and floor >= 3:
        add("lift_conflict", f"房源描述提到無須爬樓梯，欄位則標示為 {int(floor)} 樓且無電梯", lift, "電梯有無會影響租金行情，議價前先核對。")
    cook = search(text, r"(?<!不)可[以簡]?(?:開伙|炊|煮飯)")
    if cook and known(f, "can_cook") == 0:
        add("cook_conflict", "房源描述提到可開伙，欄位則標示不可開伙", cook, "建議在租約中列明可使用的爐具，例如瓦斯爐或電磁爐。", LOW)
    pet = search(text, r"(?<!非)寵物友善|(?<!不)可(?:養?[貓狗寵])")
    if pet and known(f, "can_pet") == 0 and not search(text, _rule("no_pet")[5], deny=False):
        add("pet_conflict", "房源描述提到可養寵物，欄位則標示不可飼養", pet, "建議將可飼養的寵物種類及額外費用寫入租約，方便日後核對。", LOW)
    # 租金：描述只出現一種金額、又和欄位差 3% 以上才提醒，避免一篇多間房的誤判
    rent = known(f, "rent")
    amounts = {int(m.group(1).replace(",", "")): m for m in
               re.finditer(r"(?:月租|租金|房租)金?[^\d\n,。押管]{0,8}(\d{1,3},\d{3}|\d{4,6})(?!\d|元?\s*[~\-至到])", text)}
    if rent and len(amounts) == 1:
        amount, m = next(iter(amounts.items()))
        if .5 < amount / rent < 2 and abs(amount / rent - 1) > .03:
            add("rent_conflict", f"描述寫月租 {amount:,} 元，欄位是 {int(rent):,} 元", clause_at(text, m.start(), m.end()),
                "建議確認價差是否包含其他費用，並核對租約上的月租金。")
    if mismatch := kind_mismatch(known(f, "kind"), title, known(f, "bedrooms"), known(f, "ping")):
        add("kind_conflict", mismatch, title or f"坪數：{f.get('ping')}；格局：{f.get('layout')}", "租約寫明承租範圍是整間還是單一房間，並註明衛浴是否共用。")
    elif known(f, "kind") in ("獨立套房", "分租套房"):
        room = search(text, r"(?:雅房|房)[^\n,。]{0,4}(?:共用|共享)[^\n,。]{0,3}衛浴|共用一?間?衛浴|樓?雅房\d?間?(?:出租|招租)|^[^\n]{0,12}(?<!套)雅房", r"\d套|套房|套雅|不")
        if room:
            add("kind_conflict", f"欄位標示為{f['kind']}，但房源描述較接近雅房", room, "看房時確認衛浴是否共用，再和同房型比價。")
    # 步行約每分鐘 80 公尺；超過說法很多才提醒。有實際路程就用路程，否則用直線距離（至少要走這麼遠）
    # 只看明確在講捷運的句子；YouBike、公車站，以及還沒通車的路線都不算
    m = next((m for p in (r"(?:捷運|站)[^\n,。\d]{0,8}(\d{1,2})\s*分", r"(\d{1,2})\s*分鐘?[^\n,。\d]{0,4}(?:到|至)?[^\n,。\d]{0,6}捷運")
              for m in re.finditer(p, text)
              if "捷運" in (quote := clause_at(text, m.start(), m.end())) and not re.search(NOT_WALK_TO_METRO, quote, re.I)), None)
    walk = known(f, "walk_m")
    distance = walk or known(f, "metro_distance_m")
    if m and distance:
        claimed = int(m.group(1))
        actual = distance / 80
        if actual > claimed * 1.6 + 1:
            add("metro_conflict", f"房源描述提到前往捷運站需 {claimed} 分鐘，" + (f"依道路估算，距離約 {int(distance)} 公尺，步行約需 {actual:.0f} 分鐘" if walk
                                                     else f"直線距離約 {int(distance)} 公尺，估計步行至少需 {actual:.0f} 分鐘"),
                clause_at(text, m.start(), m.end()), "看房時從捷運站實際走一次。", LOW)
    elif walk and walk > 1200 and (near := search(text, r"(?<![最附])近捷運|捷運(?:宅|旁|共構)", NOT_WALK_TO_METRO)):
        add("metro_conflict", f"房源標示近捷運，步行至最近的{f.get('walk_station')}站約需 {walk / 80:.0f} 分鐘", near,
            "建議多預留通勤時間，也可查看附近的公車站與 YouBike 站點。", LOW)
    elif distance is None and "metro" in f and (near := search(text, r"近捷運|捷運(?:宅|旁|共構)")):
        add("metro_unknown", "房源標示近捷運，但地圖位置可能標錯，無法確認" if f.get("misplaced") else "房源標示近捷運，但 591 未列出鄰近的捷運站", near, "先用地圖查最近的捷運站和步行時間。", LOW)
    return out


def missing_items(text, f, keys):
    checks = [
        ("electric", "電費計算方式", r"電費|台水?電|水電|度", ("electric_fee",), "建議在租約中註明每度電費及是否設有獨立電表。"),
        ("water", "水費", r"水費|台水|水電|含水|包水", ("water_fee", "includes_water"), "建議在租約中註明水費計算方式。"),
        ("management", "管理費", r"管理費", ("management_fee", "includes_management"), "建議在租約中註明管理費是否另計及收費金額。"),
        ("deposit", "押金", r"押金|押[一二兩\d]", ("deposit",), "押金不得超過 2 個月租金，建議在租約中註明退還時間。"),
        ("lease", "最短租期", r"租期|一年約|最短|短租|年約", ("min_lease",), "建議在租約中註明最短租期及提前解約條件。"),
        ("window", "是否有對外窗", r"窗(?!簾)", ("has_window",), "看房時確認窗戶打得開，而且通到戶外，不是對著室內或天井。"),
        ("partition", "隔間材質", r"隔間|水泥|磚牆|RC|鋼筋", (), "看房時可輕敲牆面，並留意是否聽得到隔壁的談話聲。"),
        ("lift", "是否有電梯", r"電梯|爬|步梯|樓梯|1\s*(?:F|樓)|一樓", ("has_elevator",), "看房時可走一次樓梯，評估搬家及平時提重物是否方便。"),
    ]
    whole_home = known(f, "kind") == "整層住家"
    out = []
    for key, title, pattern, columns, tip in checks:
        if whole_home and key in ("window", "partition"):
            continue
        if key in keys or re.search(pattern, text) or any(known(f, c) not in (None, 0) or (c == "has_elevator" and known(f, c) == 0) for c in columns):
            continue
        out.append(Finding(key, "資訊完整性", title, MISSING, LOW, source="系統比對", tip=tip))
    return out


def score_of(findings, missing):
    lost = sum(PENALTY[x.severity] * (0.6 if x.level == MAYBE else 1) for x in findings)
    return max(0, round(100 - lost - min(15, 3 * len(missing))))


def make_tips(findings, missing, limit=8):
    order = sorted(findings, key=lambda x: -x.severity) + missing
    return list(dict.fromkeys(x.tip for x in order if x.tip))[:limit]


def summarize(report):
    serious = [x.title for x in report.findings if x.severity == HIGH]
    middle = [x.title for x in report.findings if x.severity == MID]
    if serious:
        text = "建議優先確認：" + "、".join(serious[:3]) + "。"
    elif middle:
        text = "刊登內容未見明顯問題，仍建議確認：" + "、".join(middle[:3]) + "。"
    else:
        text = "目前未從刊登內容中發現明顯風險，仍建議實地確認屋況。"
    if report.missing:
        text += f"另有 {len(report.missing)} 項重要資訊尚未提供。"
    return text + "建議看房時再逐項確認。"


MONEY = r"(\d{1,3},\d{3}|\d{4,6})(?!\d|元?\s*-\s*\d)"      # 後面接減號的是算式
AFTER_SUBSIDY = [re.compile(r"補(?:助|貼)?[後后][^\d\n]{0,12}" + MONEY),                                  # 雙租補後$12300
                 re.compile(MONEY + r"元?\s*[是為即]?\s*(?:租金?|租屋)?補(?:助|貼)?[後后](?:的|之)?(?:價|租金|金額)")]     # 13000是補助後價格
ALREADY_CUT = re.compile(r"(?:刊登|目前|顯示|網頁)[^\n。]{0,10}已[^\n。]{0,8}(?:租補|補助|補貼)[後后]")               # 刊登價格為已扣除雙租補後價格


def after_subsidy(text, rent):
    """開價其實是扣掉租金補助後的金額時，回傳原文，否則回傳空字串。只是另外寫明補助後多少的不算。"""
    text = normalize(text)
    if m := ALREADY_CUT.search(text):
        return clause_at(text, m.start(), m.end())
    for pattern in AFTER_SUBSIDY:
        for m in pattern.finditer(text):
            if rent and int(m.group(1).replace(",", "")) == int(rent):
                return clause_at(text, m.start(), m.end())
    return ""


def analyze(description, title="", fields=None, price_rating=None):
    f = {k: None if v != v else v for k, v in dict(fields or {}).items()}   # NaN = 未知
    text = normalize(f"{title or ''}\n{description or ''}")
    found = field_findings(f)
    keys = {x.key for x in found}
    add = lambda x: (found.append(x), keys.add(x.key))

    for key, category, name, level, severity, pattern, unless, note, law, tip in RULES:
        # 591 欄位已明確寫可以的，不讓文字推測推翻
        if known(f, {"no_pet": "can_pet", "no_cook": "can_cook"}.get(key, "")) == 1 or key in keys:
            continue
        ban = key.startswith("no_") and key != "no_window"      # 樣式本身就含否定詞
        quote = search(text, pattern, unless, deny=not ban and key != "stairs",
                       context={"unnatural_death": 30, "leak": 30, "prepay": 14}.get(key, 0))
        if quote:
            if key == "stairs" and (known(f, "has_elevator") == 1 or known(f, "floor_no") in (1, 2)):
                continue
            if key == "stairs" and re.search(r"(?:無|沒有?)電梯", quote):
                name, level = "沒有電梯", SURE
            if key == "no_window" and not re.search(NO_WINDOW, quote):       # 有窗，只是面向走道；不知道有沒有另一扇
                name, level = "窗戶可能沒有對外", MAYBE
                note, tip = "窗戶面向走道或室內，採光與通風可能受限。", "建議確認有沒有其他對外窗，並留意通風和霉味。"
            if key == "no_subsidy" and ("rooftop" in keys or re.search(r"頂樓?加|115年|資格|工業|商登|政府", quote)):
                # 房子不符資格和房東禁止申請是兩回事
                category, severity, law = "租約條件", MID, ""
                note = "可能是房子本身不符合補貼條件（例如違建從 115 年起不能新申請），實際負擔會比較高。"
            add(Finding(key, category, name, level, severity, quote, note=note, law=law, tip=tip))

    if quote := after_subsidy(text, known(f, "rent")):
        add(Finding("after_subsidy", "額外費用", "開價是扣掉租金補助後的金額", SURE, HIGH, quote,
                    note="補助需自行申請。若未通過審查，須支付扣除補助前的租金。", tip="簽約前請確認補助資格，並核對租約列出的租金是否已扣除補助。"))
    price, quote = electric_price(text)
    source = "描述"
    if price is None and known(f, "electric_per_kwh"):
        price, quote, source = f["electric_per_kwh"], f"電費：{f.get('electric_fee')}", "591 欄位"
    if price is not None:
        add(Finding("electric", "額外費用", f"電費每度 {price:g} 元", SURE, MID if price >= 5 else LOW, quote, source,
                    law=LAW["electric"], tip=_rule("ac_electric")[9]))

    months, quote = deposit_months(text)
    if months and months > 2:
        add(Finding("deposit", "契約紅線", f"押金 {months} 個月", SURE, HIGH, quote, law=LAW["deposit"], tip="請在簽約前與房東確認，將押金調整至 2 個月租金以內。"))
    elif known(f, "deposit_amount") and known(f, "rent") and f["deposit_amount"] > f["rent"] * 2.01:
        add(Finding("deposit", "契約紅線", "押金超過 2 個月租金", SURE, HIGH, f"押金：{f.get('deposit')}", "591 欄位",
                    law=LAW["deposit"], tip="請在簽約前與房東確認，將押金調整至 2 個月租金以內。"))
    if x := service_fee_finding(text, f):
        add(x)
    if price_rating == "明顯低於預估租金":
        add(Finding("too_cheap", "租約條件", "租金明顯低於同類房源", MAYBE, MID, source="系統比對",
                    note="可能是屋況差異或資料誤植，也請留意不實刊登的風險。", tip="付款前，請先實地看房並核對房屋權狀及出租人身分。"))
    for x in conflicts(text, f, normalize(title)):
        add(x)

    report = Report(findings=sorted(found, key=lambda x: (-x.severity, x.level != SURE)))
    report.missing = missing_items(text, f, keys)
    report.positives = [(name, q) for name, p in POSITIVES if (q := trash_pickup(text) if p is TRASH else search(text, p, SUBSIDY_UNLESS if p is SUBSIDY else r"(?:不可|無法|不能|禁)[^\n,。]{0,4}(?:租補|補助|補貼|報稅|籍)|共用洗", deny=name not in ("可以申請租金補貼", "免仲介費", "不是頂樓加蓋", "不用爬樓梯")))]
    if "no_subsidy" in keys:
        report.positives = [x for x in report.positives if x[0] != "可以申請租金補貼"]
    if known(f, "walk_m"):
        if f["walk_m"] <= 640:
            gate = f" {f['walk_exit']} 號出口" if str(known(f, "walk_exit") or "").isalnum() else ""
            report.positives.insert(0, (f"步行至{f.get('walk_station')}站{gate}約 {max(1, round(f['walk_m'] / 80))} 分鐘", "依地圖路線估算"))
    elif known(f, "metro_distance_m") and f["metro_distance_m"] <= 500:
        report.positives.insert(0, (f"與{f.get('metro') or '捷運站'}的直線距離約 {int(f['metro_distance_m'])} 公尺", "591 欄位"))
    if known(f, "service_fee"):      # 以欄位為準，避免「帶看免費」被當成免仲介費
        report.positives = [x for x in report.positives if x[0] != "免仲介費"]
        if "不收" in f["service_fee"] and "agent_fee" not in keys:
            report.positives.append(("免仲介費", f"服務費：{f['service_fee']}"))
    elif not fee_is_free(text):
        report.positives = [x for x in report.positives if x[0] != "免仲介費"]
    report.tips = make_tips(report.findings, report.missing)
    report.score = score_of(report.findings, report.missing)
    report.summary = summarize(report)
    return report
