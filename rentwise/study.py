"""大數據課期末在找房網站上的畫面：同意、租屋偏好、喜好評分和我的紀錄。看房模式在 tour.py。公開版不會載入。"""

from datetime import datetime

import streamlit as st

from rentwise import store, transit, ui, visitor
from rentwise.paths import ROOT
from rentwise.walk import SPEED

FACES = ["非常喜歡", "喜歡", "普通", "不喜歡", "非常不喜歡"]          # 存進資料庫是 5 到 1
MOUTHS = ["M7.500 10.500q1.200-1.600 2.400 0M14.100 10.500q1.200-1.600 2.400 0M7 13.500h10a5 5 0 0 1-10 0Z", "M9 10v.01M15 10v.01M8 14q4 3.600 8 0", "M9 10v.01M15 10v.01M8.500 15h7",
          "M9 10v.01M15 10v.01M8 16q4-3.600 8 0", "M7.500 9l2.600 1.500M16.500 9l-2.600 1.500M8 16.500q4-4 8 0"]
IDENTITIES = ["學生", "上班族", "家庭"]
BUDGETS = {"8,000 元": 8000, "12,000 元": 12_000, "18,000 元": 18_000, "30,000 元": 30_000, "不限": None}
WALKS = {"5 分鐘內": 5, "10 分鐘內": 10, "20 分鐘內": 20, "不限": None}
NEEDS = {"可租補": "can_subsidy", "電梯": "has_elevator", "陽台": "has_balcony", "洗衣機": "has_washer", "可開伙": "can_cook", "可養寵物": "can_pet"}
POPULAR = 7             # 偏好裡先列幾個房源最多的行政區
ASK = "ask_likes"       # 同意之後、按了修改之後，要打開偏好


def styles():
    """五個表情畫成遮罩，顏色才能跟著按鈕變。"""
    icon = lambda path: ("url(\"data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 24 24' fill='none' stroke='%23000' stroke-width='1.5' stroke-linecap='round' stroke-linejoin='round'%3E"
                         f"%3Ccircle cx='12' cy='12' r='10'/%3E%3Cpath d='{path}'/%3E%3C/svg%3E\")")
    faces = "".join(f'[class*="st-key-like_"] button:nth-of-type({i}), .face.f{6 - i} {{ --face: {icon(path)}; }}\n' for i, path in enumerate(MOUTHS, 1))
    return f'<style>{(ROOT / "assets" / "study.css").read_text(encoding="utf-8")}{faces}</style>'


def faces(label, key, **more):
    """五個表情選一個，回傳 5 到 1；還沒選是 None。"""
    picked = st.segmented_control(label, FACES, key=f"like_{key}", width="stretch", format_func=lambda x: x.replace("非常", "非常\u200b"), **more)
    return 5 - FACES.index(picked) if picked else None


# ---------- 同意和偏好 ----------

@st.dialog("可以記錄你怎麼找房嗎？", width="medium", dismissible=False)
def consent():
    st.html('<p>這是大數據課的研究。不同意也能照常找房，功能完全一樣。</p><div class="pair"><div><h3>會記錄</h3><ul><li>搜尋條件、看了哪些房源、看多久</li><li>收藏、比較、費用試算和避雷</li><li>你自己給的喜好評分</li></ul></div>'
            '<div><h3>不會記錄</h3><ul><li>姓名、信箱、電話、IP</li><li>你打的字和貼上的內容</li><li>攝影機畫面，要用時會另外問你</li></ul></div></div><p class="soft">資料只存在這台電腦，用代號代替你，隨時可以停止或全部刪除。</p>')
    no, yes = st.columns(2)
    if no.button("不同意，直接找房", key="consent_no", width="stretch"):
        visitor.decline()
        st.rerun()
    if yes.button("同意，開始", key="consent_yes", width="stretch"):
        visitor.agree()
        st.session_state[ASK] = True
        st.rerun()


def close_likes():
    st.session_state.pop(ASK, None)


@st.dialog("你想找什麼樣的房子？", width="medium", on_dismiss=close_likes)
def preferences(areas):
    """areas：行政區，房源多的在前。"""
    now, name = visitor.likes(), lambda options, value: next((k for k, v in options.items() if v == value and v is not None), None)
    st.html("<p>五題都可以不填，之後也能改。</p>")
    identity = st.pills("你是", IDENTITIES, default=now["identity"], key="my_identity")
    budget = st.pills("每月租金上限", list(BUDGETS), default=name(BUDGETS, now["budget"]), key="my_budget")
    first = areas[:POPULAR]
    near = st.pills("想住哪一區，可以選好幾個", first, selection_mode="multi", default=[x for x in now["districts"] if x in first], key="my_areas")
    others = st.multiselect("其他行政區", areas[POPULAR:], default=[x for x in now["districts"] if x in areas[POPULAR:]], key="my_other_areas", placeholder="輸入行政區")
    walk = st.pills("走到捷運站", list(WALKS), default=name(WALKS, now["max_walk_m"] and round(now["max_walk_m"] / SPEED)), key="my_walk")
    needs = st.pills("一定要有，可以選好幾個", list(NEEDS), selection_mode="multi", default=[x for x in now["needs"] if x in NEEDS], key="my_needs")
    skip, save = st.columns(2)
    if skip.button("跳過", key="likes_skip", width="stretch"):
        close_likes()
        st.rerun()
    if save.button("儲存", key="likes_save", width="stretch"):
        minutes = WALKS.get(walk)
        visitor.save_likes(identity, BUDGETS.get(budget), [*near, *others], minutes and int(minutes * SPEED), needs)
        close_likes()
        st.rerun()


def ask(df):
    """還沒回答的先問要不要參加，同意後問偏好。"""
    if visitor.status() == visitor.NEW:
        consent()
    elif st.session_state.get(ASK) and visitor.who():
        preferences(df["district"].value_counts().index.tolist())


# ---------- 找房頁上的記錄 ----------

def searched(chosen, place, words):
    """記搜尋條件。打的字可能有個人資料，只記有沒有用關鍵字。"""
    low, high = chosen["rent"]
    visitor.searched({"district": "、".join(chosen["districts"]) or chosen["city"], "kind": "、".join(chosen["kinds"]), "min_rent": low, "max_rent": high if high < store.RENT_MAX else None, "max_total": chosen["total"],
                      "wants": "、".join(chosen["wants"]), "avoids": "、".join(chosen["avoids"]), "to": transit.short(place) if place else None, "within": chosen["within"], "walk_minutes": chosen["walk_minutes"], "min_ping": chosen["min_ping"],
                      "words": bool(words)})


@st.cache_resource(show_spinner=False)
def _dwell(changed):
    return st.components.v2.component("dwell", html="<span hidden></span>", js=(ROOT / "assets" / "dwell" / "dwell.js").read_text(encoding="utf-8"), isolate_styles=False)


def opened(f):
    """打開一間房源：記一次點擊，再開始算看多久。"""
    if not visitor.on():
        return
    state = st.session_state
    if state.get("opened") != f["id"]:
        state["opened"], state["opens"] = f["id"], state.get("opens", 0) + 1
        state.pop("view_row", None)
        visitor.log("click", f["id"], f["rent"])
    timing(int(f["id"]), int(f["rent"]))


@st.fragment
def timing(number, rent):
    def done():
        st.session_state["view_row"] = visitor.watched(number, rent, st.session_state["dwell"].get("seconds"), st.session_state.get("view_row"))
    with st.container(key="dwell_box"):
        _dwell((ROOT / "assets" / "dwell" / "dwell.js").stat().st_mtime)(key="dwell", data={"visit": f"{number}-{st.session_state['opens']}"}, on_seconds_change=done)


def tried(f, settings):
    """改了費用試算的用量就記一次；一次開頁只記一次。"""
    state, now = st.session_state, repr(settings)
    before = state.get("cost_before")
    if before is None or before[0] != f["id"]:
        state["cost_before"] = f["id"], now
    elif before[1] not in (now, "done"):
        state["cost_before"] = f["id"], "done"
        visitor.log("cost", f["id"], f["rent"])


def rating(f):
    """價格卡片裡的喜好評分。"""
    if not visitor.on():
        return
    key = f"like_{f['id']}"
    if key not in st.session_state and (before := visitor.rated(f["id"])):
        st.session_state[key] = FACES[5 - before]

    def done():
        picked = st.session_state[key]
        visitor.rate(f["id"], 5 - FACES.index(picked) if picked else None)
    with st.container(key="rate"):
        faces("喜歡這間嗎？", f["id"], on_change=done)


def invite(f):
    """房源頁的看房模式入口。"""
    if visitor.on():
        st.html(f'<div class="invite"><div><h2>用看房模式，專心看照片</h2><p>一次看一間，看完再告訴你租金和行情。可以開攝影機，也可以不開。</p></div><a class="go" href="?page=see&amp;from={int(f["id"])}">開始看房模式</a></div>')


def line():
    """每頁最下面：現在有沒有在記錄。"""
    now, code = visitor.status(), visitor.who()
    if now == visitor.YES:
        text, on = f"正在記錄你的操作，代號 {code}", " on"
    elif now == visitor.PAUSED:
        text, on = f"已停止記錄，代號 {code}", ""
    else:
        text, on = "沒有記錄你的操作", ""
    st.html(f'<p class="recording{on}"><i></i>{text}{'<a href="?page=try">體驗流程</a>' if code else ""}<a href="?page=mine">{"我的紀錄" if code else "參加研究"}</a></p>')


# ---------- 我的紀錄 ----------

@st.dialog("要刪除你的資料嗎？")
def confirm_forget():
    st.html(f"<p>{visitor.who()} 的操作、評分、表情統計和收藏會全部刪掉，救不回來。</p>")
    no, yes = st.columns(2)
    if no.button("先不要", key="forget_no", width="stretch"):
        st.rerun()
    if yes.button("全部刪除", key="forget_yes", width="stretch"):
        visitor.forget()
        fresh()
        st.rerun()


def fresh():
    """換人或刪除後，頁面不能留著上一位的選擇。"""
    for key in [k for k in st.session_state if str(k).startswith(("like_", "my_", "tour", "watch", "opened", "opens", "view_row", "cost_before", ASK, "until", "trial", "explore"))]:
        del st.session_state[key]
    st.query_params.clear()


def go(page=""):
    """換到另一頁，不重新載入。看到一半的看房模式就結束。"""
    st.session_state.pop("tour", None)
    st.session_state.pop("watch", None)
    st.query_params.clear()
    if page:
        st.query_params["page"] = page


def change_person():
    visitor.next_person()
    fresh()


def told(now):
    """偏好寫成一句話。"""
    parts = [now["identity"], f"{now['budget']:,} 元以內" if now["budget"] else None, "、".join(now["districts"]), f"走路 {round(now['max_walk_m'] / SPEED)} 分鐘內到捷運" if now["max_walk_m"] else None, "、".join(now["needs"])]
    return "，".join(x for x in parts if x) or "還沒填"


def option(name, text, label, key, **more):
    with st.container(key=f"mine_{key}", horizontal=True, vertical_alignment="center", horizontal_alignment="distribute"):
        st.html(f"<p><b>{name}</b>{ui.e(text)}</p>", width="stretch")
        return st.button(label, key=key, **more)


def mine():
    code = visitor.who()
    with st.container(key="mine"):
        if not code:
            st.html('<h1 class="page">我的紀錄</h1><p>你沒有參加研究，所以沒有任何紀錄。</p>')
            if st.button("看參加說明", key="join"):
                consent()
            return
        n = visitor.summary()
        at = datetime.fromisoformat(n["consent_at"]).strftime("%m/%d %H:%M 同意記錄") if n["consent_at"] else ""
        rows = {"看過的房源": f"{n['homes']} 間", "搜尋": f"{n['searches']} 次", "收藏和比較": f"{n['kept']} 次", "試算、避雷、前往 591": f"{n['tools']} 次", "租屋偏好探索": f"{n['explored']} 次", "喜好評分": f"{n['ratings']} 個", "表情統計": f"{n['moods']} 間，沒有照片和影片"}
        st.html(f'<h1 class="page">我的紀錄</h1><p>代號 {code}，{at}</p><dl>' + "".join(f"<div><dt>{k}</dt><dd>{v}</dd></div>" for k, v in rows.items()) + "</dl>")
        with st.container(key="mine_box"):
            if option("租屋偏好", told(visitor.likes()), "修改", "edit"):
                st.session_state[ASK] = True
                st.rerun()
            if visitor.on():
                option("停止記錄", "之前的資料會留著，之後的操作不再記", "停止記錄", "stop", on_click=visitor.pause)
            else:
                option("已經停止記錄", "想繼續參加再打開就好", "繼續記錄", "again", on_click=visitor.resume)
            option("換下一位體驗", "給下一個人新的代號，收藏也會分開", "換人", "swap", on_click=change_person)
            if option("刪除我的資料", f"{code} 的紀錄全部刪掉，救不回來", "刪除", "forget"):
                confirm_forget()
