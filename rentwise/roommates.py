"""室友：現在住了誰、是男是女、水電怎麼分。看雅房和分租套房；整層住家有寫到室友性別的也算，因為有房東把雅房登成整層住家。

只整理房東寫出來的內容，沒寫就是沒寫。「徵女室友」「限女性」是在挑新房客，不代表現在的室友，不能混在一起。
"""

import re

from rentwise import risk

SHARED = ["分租套房", "雅房"]
MISLABELED = "整層住家"
WOMEN, MEN, BOTH, SOME, UNKNOWN = "皆為女性", "皆為男性", "男女合住", "僅提供部分室友資訊", "未提供"
GROUPS = [WOMEN, MEN, BOTH, SOME]

NUM = {"一": 1, "二": 2, "兩": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7}
FEMALE = re.compile(r"女|妹|小姐|姐姐|姊姊|👩|♀")
MALE = re.compile(r"男|小哥|弟弟|先生|👨|♂")
JOB = re.compile(r"學生(?!證)|研究所|碩士|博士|大學生|上班族|工程師|[老教律醫廚]師|設計師|美甲師|護理|空服|公務|公教|業務|主管|運動員|保全|會計|畫家|建模|行銷|科技業|金融|餐飲|情侶|夫妻|外籍|國際")
# A房：上班族女孩、RoomB|男生|上班族、套房｜老師女孩
ROOM = re.compile(r"^[^\w\n]*((?:room\s*[a-h1-9]|[a-h][1-9]?|r[1-9])\s*(?:[雅套]?房)?|[雅套]房\s*[a-h1-9]?|[前後左右]?[雅套]房)\s*[^\w\s]*[:|/\-–—_~ ]+\s*(.+)$", re.I)
OPEN = re.compile(r"招[租募生]|待租|空房|出租中|可入住|可租|這間|本房|徵|等你|等妳|就是你|你/妳|預約|月租|限[男女一1單]|坪數|對外窗|陽台")
NOW = re.compile(r"室友|房客|現住|同住|合住|住戶|目前.{0,12}住")
# 只有職業時要寫得像在介紹人，「為確保住戶安全，學生看屋」不算
INTRO = re.compile(r"(?:室友|房客|現住|住戶)[^\n,]{0,6}(?:皆|都|均|是|為|有|從事|多|:|_)[^\n,]{0,16}?(?:" + JOB.pattern + r")|(?:目前|現住)有?[^\n,]{0,4}位[^\n,]{0,8}(?:" + JOB.pattern + ")")
BUILDING = re.compile(r"整棟|大樓|社區|鄰居")
# 在講想找誰，或誰不能住
WANT = re.compile(r"過去|待尋|徵|誠找|想找|找.{0,8}室友|尋找|需要|限|歡迎|希望|期待|徵求|謝絕|婉拒|止步|不拘|皆可|均可|都可|不租|適合|優先|加入|新室友|招募|不限|致歉|當室友|相約|你的|若是|如果|一起合租")
EVERY = r"(?:皆|都|均|全|只有|清一色)[^\n,。男女]{0,8}"
BILLS = re.compile(r"(?:水|電|瓦斯|能源|帳單)[^\n。]{0,24}?(?:均分|均攤|平分|平攤|分攤|分擔|平均(?!電費|單價|金額|電價)|人頭)[^\n。,]{0,8}")


EMPTY = {"group": UNKNOWN, "women": 0, "men": 0, "quotes": [], "bills": ""}


def sentences(text):
    return [x.strip() for x in re.split(r"[\n。!?;]+", text) if x.strip()]


def rooms(lines):
    """逐房介紹的那幾行，要有人的性別或職業才算。"""
    out = []
    for line in lines:
        m = ROOM.match(line)
        if m and not OPEN.search(m[2]) and (FEMALE.search(m[2]) or MALE.search(m[2]) or JOB.search(m[2])):
            out.append((line, m[2]))
    return out


def counts(text):
    """「3女」「兩位女性」「三位年輕上班族男生」各有幾人。"""
    total = {"女": 0, "男": 0}
    for n, sex in re.findall(r"([1-7一二兩三四五六七])\s*(?:位|個|名)?[^\n,。、+和及\d男女]{0,8}([男女])", text):
        total[sex] += NUM.get(n) or int(n)
    return total


def headcount(text):
    """一間房住了幾女幾男。沒寫人數就當一位。"""
    women, men = counts(text).values()
    return (women, men) if women or men else (int(bool(FEMALE.search(text))), int(bool(MALE.search(text))))


def group_of(women, men):
    return BOTH if women and men else WOMEN if women else MEN if men else SOME


def read(f):
    kind = f.get("kind")
    if kind != MISLABELED:
        return parse(f) if kind in SHARED else dict(EMPTY, quotes=[])
    found = parse(f)
    return found if found["group"] in (WOMEN, MEN, BOTH) else dict(EMPTY, quotes=[])


def parse(f):
    """回傳 {group, women, men, quotes, bills}。women、men 是確定的人數，不確定就是 0。"""
    result = dict(EMPTY, quotes=[])
    text = risk.normalize(f"{f.get('title') or ''}\n{f.get('description') or ''}")
    lines = sentences(text)
    split = BILLS.search(text)
    result["bills"] = split[0].strip(" 】)(:-") if split else ""
    listed = [people for _, people in rooms(lines)]
    if listed:
        known = [headcount(x) for x in listed]
        women, men = sum(w for w, _ in known), sum(m for _, m in known)
        # 有人沒寫性別，就不能說「都是」，也不寫人數
        full = all(w or m for w, m in known)
        group = group_of(women, men) if full or (women and men) else SOME
        return {**result, "group": group, "women": women if full else 0, "men": men if full else 0, "quotes": [x for x, _ in rooms(lines)]}
    for i, line in enumerate(lines):
        # 「目前的好室友：」下一行才是內容
        below = i > 0 and re.search(r"室友[^\n]{0,4}[:】]$", lines[i - 1])
        if not NOW.search(line) and not below or BUILDING.search(line):
            continue
        said = ",".join(x for x in line.split(",") if not WANT.search(x))
        women, men = counts(said).values()
        partial = "共用" in said            # 「和一位女房客共用廁所」只說了其中一位
        if not NOW.search(said) and not (below and (women or men)):
            continue
        if re.search(r"有男有女|男女(?:都有|各|混)", said) or (women and men):
            found = BOTH
        elif not partial and not MALE.search(said) and (women or re.search(EVERY + "女|女(?:生|性)?室友|現住女", said)):
            found = WOMEN
        elif not partial and not FEMALE.search(said) and (men or re.search(EVERY + "男|男(?:生|性)?室友|現住男", said)):
            found = MEN
        elif INTRO.search(said) or re.search(r"(?:房客|室友)以[男女]|(?:另一|位)[^\n,]{0,2}[男女](?:生|性)?(?:房客|室友)", said):
            found = SOME
        else:
            continue
        if result["group"] == UNKNOWN or (result["group"] == SOME and found != SOME):
            whole = found not in (SOME, UNKNOWN)
            quote = "，".join(x.strip() for x in said.split(",") if NOW.search(x) or FEMALE.search(x) or MALE.search(x) or JOB.search(x))
            result.update(group=found, women=women if whole else 0, men=men if whole else 0, quotes=[quote])
    return result


def short(info):
    """卡片上的一句話。"""
    people = [f"{info[k]} {n}" for k, n in (("women", "女"), ("men", "男")) if info[k]]
    return " ".join(people) if people else info["group"]
