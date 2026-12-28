"""大數據課期末在找房網站上的畫面：同意、租屋偏好、喜好評分和我的紀錄。看房模式在 tour.py。公開版不會載入。"""

from datetime import datetime

import streamlit as st

from rentwise import marketing, store, transit, ui, visitor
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


# ---------- 試測或正式研究 ----------

def phase():
    """現在的紀錄算試測還是正式：(樣式, 標題, 說明)。wrong 是已經正式開始，卻還在用試測的代號。"""
    code, first = visitor.who(), datetime.fromisoformat(marketing.FORMAL_FROM)
    start = f"{first.year} 年 {first.month} 月 {first.day} 日"
    if code and visitor.pilot():
        if visitor.formal():
            return "wrong", f"{code} 是試測代號，請先換下一位", "正式研究已經開始。用這個代號繼續體驗，紀錄不會列入研究結果。"
        return "pilot", "目前為試測", f"代號 {code} 的紀錄只用來檢查流程，不列入研究結果。正式研究從 {start}開始。"
    if code:
        return "real", "目前為正式研究", f"代號 {code} 的紀錄會列入研究結果。換另一個人體驗前，請先換下一位。"
    if visitor.formal():
        return "real", "目前為正式研究", "同意參加後會取得新代號，紀錄會列入研究結果。"
    return "pilot", "目前為試測", f"現在參加的紀錄只用來檢查流程，不列入研究結果。正式研究從 {start}開始。"


@st.dialog("確定換下一位體驗嗎？")
def confirm_swap():
    if code := visitor.who():
        said = f"{code} 的紀錄和收藏會保留，但換人後不能再用這個代號繼續。下一位同意後會取得新代號。"
    elif visitor.visiting():
        said = "你沒有參加研究，這次的收藏會刪除，無法復原。下一位會從空的收藏開始。"
    else:
        said = "這台電腦原本的收藏會保留，下一位看不到，也會從空的收藏開始。之後可以在「我的紀錄」回到原本的收藏。"
    st.html(f"<p>{said}</p>")
    no, yes = st.columns(2)
    if no.button("取消", key="swap_no", width="stretch"):
        st.rerun()
    if yes.button("換下一位", key="swap_yes", type="primary", width="stretch", on_click=change_person):
        st.rerun()


def must_swap():
    """正式研究開始了還在用試測代號：每一頁最上面都提醒（ask），流程頁就不再重複。"""
    return visitor.on() and phase()[0] == "wrong"


def stage(place="page"):
    """試測或正式研究的標示。place：放在頁面（有人在體驗時，旁邊有換下一位）或同意視窗；兩個會同時出現，名稱不能一樣。"""
    look, name, text = phase()
    with st.container(key=f"stage_{look}_{place}", horizontal=True, vertical_alignment="center", horizontal_alignment="distribute"):
        st.html(f"<p><b>{name}</b>{text}</p>", width="stretch")
        if place == "page" and visitor.who() and st.button("換下一位體驗", key="phase_swap", type="primary" if look == "wrong" else "secondary"):
            confirm_swap()


# ---------- 同意和偏好 ----------

CONSENT = """<div class="consent"><p>我們希望了解租客如何搜尋、比較和選擇房源，進一步改善 RentWise 的個人化推薦。</p>
<p>本研究為大數據課程專案，自由參加。即使不參加，仍可正常使用找房功能，也能玩「你有多懂租？」。</p>
<h3>我們會記錄哪些資料？</h3><ul><li>搜尋條件、瀏覽房源和停留時間</li><li>收藏、房源比較和費用試算等操作</li><li>租屋偏好、挑戰作答和房源評分</li></ul>
<h3>會使用攝影機嗎？</h3><p>目前不會開啟攝影機。進入「你有多懂租？」時，系統會另外詢問你是否願意參加表情研究。</p>
<h3>我的資料如何保存？</h3><p>研究資料以代號保存在這台研究電腦。你可以隨時前往頁尾的「我的紀錄」，暫停記錄，或刪除個人研究資料與收藏。</p>
<details><summary>查看完整資料說明</summary><ul><li>研究紀錄不包含姓名、信箱、電話和 IP 位址。</li><li>搜尋時輸入的關鍵字只記錄有沒有使用，不記錄內容。貼到租屋避雷的房源描述也不列入研究紀錄。</li>
<li>暫停記錄後，先前的紀錄會保留；選擇刪除，才會連同收藏一起移除。</li><li>研究後台使用 AI 撰寫建議時，只會送出整群人的平均數字，不包含代號和個人紀錄。</li></ul></details></div>"""


@st.dialog("願意參加租屋推薦研究嗎？", width="medium", dismissible=False)
def consent():
    stage("ask")
    st.html(CONSENT)
    no, yes = st.columns(2)
    if no.button("不參加，繼續找房", key="consent_no", width="stretch"):
        visitor.decline()
        st.rerun()
    if yes.button("同意記錄，參加研究", key="consent_yes", width="stretch"):
        visitor.agree()
        st.session_state[ASK] = True
        st.rerun()


def close_likes():
    st.session_state.pop(ASK, None)


@st.dialog("你想找什麼樣的房子？", width="medium", on_dismiss=close_likes)
def preferences(areas):
    """areas：行政區，房源多的在前。"""
    now, name = visitor.likes(), lambda options, value: next((k for k, v in options.items() if v == value and v is not None), None)
    st.html("<p>下列資料可略過，之後可在「我的紀錄」修改。</p>")
    identity = st.pills("目前的租屋情境（選填）", IDENTITIES, default=now["identity"], key="my_identity")
    budget = st.pills("月租上限，只計算房租", list(BUDGETS), default=name(BUDGETS, now["budget"]), key="my_budget")
    first = areas[:POPULAR]
    near = st.pills("想住的地區（可複選）", first, selection_mode="multi", default=[x for x in now["districts"] if x in first], key="my_areas")
    others = st.multiselect("其他行政區", areas[POPULAR:], default=[x for x in now["districts"] if x in areas[POPULAR:]], key="my_other_areas", placeholder="輸入行政區")
    walk = st.pills("步行到捷運站", list(WALKS), default=name(WALKS, now["max_walk_m"] and round(now["max_walk_m"] / SPEED)), key="my_walk")
    needs = st.pills("必要設備（可複選）", list(NEEDS), selection_mode="multi", default=[x for x in now["needs"] if x in NEEDS], key="my_needs")
    skip, save = st.columns(2)
    if skip.button("略過", key="likes_skip", width="stretch"):
        close_likes()
        st.rerun()
    if save.button("儲存", key="likes_save", width="stretch"):
        minutes = WALKS.get(walk)
        visitor.save_likes(identity, BUDGETS.get(budget), [*near, *others], minutes and int(minutes * SPEED), needs)
        close_likes()
        st.rerun()


def ask(df):
    """還沒回答的先問要不要參加，同意後問偏好。"""
    if must_swap():
        stage()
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
        st.html(f'<div class="invite"><div><h2>分階段看房研究（舊版）</h2><p>分開看照片、開價和預估租金，各評一次，可以不開攝影機。新版挑戰請到「你有多懂租？」。</p></div><a class="go" href="?page=see&amp;from={int(f["id"])}">開始體驗</a></div>')


def line():
    """每頁最下面：現在有沒有在記錄。"""
    now, code = visitor.status(), visitor.who()
    if now == visitor.YES:
        text, on = f"研究記錄中，代號 {code}（{'試測' if visitor.pilot() else '正式研究'}）", " on"
    elif now == visitor.PAUSED:
        text, on = f"已暫停研究記錄，代號 {code}", ""
    else:
        text, on = "目前未參加研究", ""
    st.html(f'<p class="recording{on}"><i></i>{text}{'<a href="?page=try">體驗流程</a>' if code else ""}<a href="?page=mine">{"我的紀錄" if code else "參加研究或換人"}</a></p>')


# ---------- 我的紀錄 ----------

@st.dialog("確定刪除研究紀錄和收藏嗎？")
def confirm_forget():
    st.html(f"<p>代號 {visitor.who()} 的研究紀錄、表情統計和收藏會全部刪除，刪除後無法復原。</p>")
    no, yes = st.columns(2)
    if no.button("取消", key="forget_no", width="stretch"):
        st.rerun()
    if yes.button("確認刪除紀錄與收藏", key="forget_yes", width="stretch"):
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


def back_home():
    visitor.go_home()
    fresh()


def told(now):
    """偏好寫成一句話。"""
    parts = [now["identity"], f"{now['budget']:,} 元以內" if now["budget"] else None, "、".join(now["districts"]), f"步行 {round(now['max_walk_m'] / SPEED)} 分鐘內到捷運" if now["max_walk_m"] else None, "、".join(now["needs"])]
    return "，".join(x for x in parts if x) or "還沒填"


def option(name, text, label, key, **more):
    with st.container(key=f"mine_{key}", horizontal=True, vertical_alignment="center", horizontal_alignment="distribute"):
        st.html(f"<p><b>{name}</b>{ui.e(text)}</p>", width="stretch")
        return st.button(label, key=key, **more)


def mine():
    code = visitor.who()
    with st.container(key="mine"):
        if not code:
            st.html('<h1 class="page">我的紀錄</h1><p>你目前沒有參加研究，所以沒有研究紀錄。</p>')
            if st.button("查看參加說明", key="join"):
                consent()
            with st.container(key="mine_box"):
                if option("換下一位體驗", "多人輪流使用這台電腦時，換人後會重新詢問是否參加，看不到你的收藏", "換下一位", "swap"):
                    confirm_swap()
                if visitor.visiting():
                    option("結束輪流體驗", "刪除這次的收藏，回到這台電腦原本的收藏", "回到原本的收藏", "home", on_click=back_home)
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
                option("暫停記錄", "先前的紀錄會保留，暫停期間不新增研究紀錄", "暫停記錄", "stop", on_click=visitor.pause)
            else:
                option("已暫停記錄", "可以隨時恢復，先前的紀錄仍會保留", "繼續記錄", "again", on_click=visitor.resume)
            option("換下一位體驗", "保留目前代號的紀錄與收藏，下一位同意後會取得新代號。同一台電腦請一次只由一位體驗", "換下一位", "swap", on_click=change_person)
            if option("刪除研究紀錄和收藏", f"刪除 {code} 的研究紀錄和收藏，刪除後將無法復原", "刪除", "forget"):
                confirm_forget()
