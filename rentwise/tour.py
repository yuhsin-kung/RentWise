"""看房模式和價格揭露。一次看一間：先只看照片，再告訴租金，最後告訴行情，每一步都問喜不喜歡。

從房源頁進來的那一間已經知道租金，只評喜好，不算進價格實驗。其他六間是沒看過的，比行情高、差不多、比行情低各兩間，順序打散。
開著攝影機時，每一步記一段表情平均；看的時候不顯示結果，免得影響反應。
"""

import random

import pandas as pd
import streamlit as st

from rentwise import store, study, ui, visitor
from rentwise.paths import ROOT

EACH = 2                                    # 每一種價位幾間
STAGES = ["photo", "rent", "fair_rent"]     # 只看照片、知道租金、知道行情
NAMES = ["看照片", "看租金", "看行情"]
ASKS = ["只看房間，你喜歡嗎？", "知道租金後，你喜歡嗎？", "知道行情後，你喜歡嗎？"]
NEXT = ["看租金", "看行情", "看下一間"]
KNOWN = "known"                             # 從房源頁帶進來、已經知道租金的那一間
PHOTOS, FEWEST = 8, 4                       # 最多放幾張照片、至少要幾張才選
CLOSE, FAR = .05, .5                        # 差不多：和預估差 5% 以內；差超過五成多半是資料有問題
SHORTEST = 1                                # 表情至少記到幾秒才算
MOVED = 10                                  # 開心的比例差幾個百分點，才說有變化
USUAL = "平常"


# ---------- 選房源 ----------

def choose(df, likes, seen, rng=random):
    """選六間沒看過的。盡量符合偏好，不夠再放寬；回傳編號，順序打散。"""
    gap = df["rent"] / df["predicted_rent"] - 1
    df = df[df["predicted_rent"].notna() & df["social_housing"].isna() & (gap.abs() <= FAR) & ~df["id"].isin(seen) & (df["images"].fillna("").str.count("https://img") >= FEWEST)]
    df = df.drop_duplicates("images").drop_duplicates(["lat", "lng", "kind", "rent"])
    gap = gap.loc[df.index]
    price = df["rent"] <= likes["budget"] if likes["budget"] else pd.Series(True, df.index)
    area = df["district"].isin(likes["districts"]) if likes["districts"] else pd.Series(True, df.index)
    rest = df["walk_m"] <= likes["max_walk_m"] if likes["max_walk_m"] else pd.Series(True, df.index)
    for name in likes["needs"]:
        rest &= df[study.NEEDS[name]] == 1
    kinds = {"high": df["rent"] > df["rent_high"], "near": gap.abs() <= CLOSE, "low": df["rent"] < df["rent_low"]}
    picked = []
    for kind in kinds.values():
        mine = []
        for wide in (price & area & rest, price & area, price, pd.Series(True, df.index)):
            pool = [int(x) for x in df.loc[kind & wide, "id"] if x not in picked and x not in mine]
            mine += rng.sample(pool, min(EACH - len(mine), len(pool)))
            if len(mine) == EACH:
                break
        picked += mine
    rng.shuffle(picked)
    return picked


# ---------- 進度 ----------

def start(df, everything):
    came = st.query_params.get("from", "")
    first = int(came) if came.isdecimal() and len(came) < 16 and (everything["id"] == int(came)).any() else None
    homes = choose(df, visitor.likes(), visitor.seen() | ({first} if first else set()))
    return {"first": first, "homes": ([first] if first else []) + homes, "at": 0, "stage": KNOWN if first else 0, "camera": None, "usual": False, "over": not homes and not first, "seen": {}}


def part(tour):
    return f"{tour['homes'][tour['at']]}:{tour['stage']}"


def keep_mood(tour, watch, name, stage, listing=None):
    """把這一段的表情存起來，回傳和平常比，開心多幾個百分點。沒讀到臉是 None。"""
    watch.stop()
    kept = watch.result(name)
    if not tour["camera"] or not kept or kept["seconds"] < SHORTEST:
        return None
    visitor.felt(stage, kept, listing)
    change = watch.change(name, USUAL)
    return None if change is None else float(change[3])


def forward(tour, home, liking_key, save_key):
    """評完這一步：存起來，換下一步或下一間。"""
    liking = 5 - study.FACES.index(st.session_state[liking_key])
    watch, stage, number = st.session_state.get("watch"), tour["stage"], home["id"]
    mood = keep_mood(tour, watch, part(tour), STAGES[-1] if stage == KNOWN else STAGES[stage], number) if watch else None
    if stage == KNOWN:
        visitor.rate(number, liking)
        return next_home(tour)
    last = stage == len(STAGES) - 1
    save = bool(st.session_state.get(save_key)) if last else None
    visitor.priced(STAGES[stage], tour["at"] + (0 if tour["first"] else 1), number, liking, save)
    seen = tour["seen"].setdefault(number, {"likings": [], "moods": []})
    seen["likings"].append(liking)
    seen["moods"].append(mood)
    if not last:
        tour["stage"] += 1
        return None
    from rentwise import favorites
    if save and number not in favorites.saved():
        favorites.toggle(number, home["rent"], home["title"])
    return next_home(tour)


def next_home(tour):
    tour["at"], tour["stage"] = tour["at"] + 1, 0
    tour["over"] = tour["at"] >= len(tour["homes"])


def finish(tour):
    tour["over"] = True


def use_camera(tour, on):
    tour["camera"] = on
    if not on:
        st.session_state.pop("until", None)
        if "watch" in st.session_state:
            st.session_state["watch"].stop()


# ---------- 畫面 ----------

def bar(count, label, act, args=()):
    with st.container(key="tour_bar", horizontal=True, vertical_alignment="center", horizontal_alignment="right"):
        st.html(f"<p>{count}</p>", width="content")
        return st.button(label, key="tour_out", on_click=act, args=args)


@st.cache_resource(show_spinner=False)
def _viewer(changed):
    return st.components.v2.component("viewer", html='<div class="viewer"></div>', js=(ROOT / "assets" / "viewer" / "viewer.js").read_text(encoding="utf-8"), isolate_styles=False)


def ask_camera(tour):
    """開攝影機前另外問一次。模型沒下載就只能評分。"""
    from rentwise import emotion
    with st.container(key="tour_ready"):
        st.html('<h1>要開攝影機一起看嗎？</h1><p>我們想知道，看到房間和租金時，表情會不會變。</p><ul class="dots"><li>畫面只在這台電腦上計算，不存照片和影片，也不上傳</li><li>只留下每種表情的平均比例</li>'
                "<li>隨時可以關掉，關掉後還是能繼續評分</li><li>電腦讀的是臉看起來的樣子，不等於真正的心情</li></ul>")
        no, yes = st.columns(2)
        no.button("不開，只評分", key="camera_no", width="stretch", on_click=use_camera, args=(tour, False))
        yes.button("同意，開啟攝影機", key="camera_yes", width="stretch", on_click=use_camera, args=(tour, True), disabled=not emotion.ready())
        st.html('<p class="soft">' + ("開啟後，先看著螢幕 5 秒，記下你平常的表情。" if emotion.ready() else "這台電腦還沒有表情模型，所以只能評分。要用時先執行 uv run python -m rentwise.emotion。") + "</p>")


@st.fragment(run_every=.4)
def measuring(watch, playing):
    from rentwise import camera
    if playing and watch.live() is None:
        st.html("<p>沒看到臉，請坐到畫面中間，光線亮一點</p>")
    camera.countdown(watch, playing)


@st.fragment(run_every=1)
def camera_note(watch, playing):
    st.html(f'<p class="soft">{"攝影機沒有開，請允許瀏覽器使用攝影機" if not playing else "攝影機開著" if watch.live() is not None else "沒看到臉，請坐到畫面中間"}</p>')


def usual(tour, left, playing):
    """看房前先記 5 秒平常的表情。"""
    from rentwise import camera
    watch = st.session_state["watch"]
    with left, st.container(key="tour_usual"):
        st.html("<h1>先記下你平常的表情</h1><p>看著螢幕，臉放輕鬆就好。每個人平常的表情不一樣，之後的反應會和這個比。</p>")
        running = "until" in st.session_state
        if not playing:
            st.html('<p class="soft">等攝影機打開。瀏覽器問能不能使用攝影機時，請按允許。</p>')
        st.button("開始記 5 秒", key="usual_go", type="primary", disabled=not playing or running, on_click=camera.record, args=(watch, USUAL, camera.SECONDS))
        measuring(watch, playing)


def about(f):
    walk = f"・{ui.walk_text(f)}" if f.get("walk_m") else ""
    return f'<h2>{ui.e(f["district"])}{ui.e(f["kind"])}</h2><p class="soft">{ui.e(ui.ping_text(f.get("ping")))}・{ui.e(ui.floor_text(f))}{ui.e(walk)}</p>'


def price_gap(f):
    """開價和預估的中間值：兩條長條，加上一句話。"""
    rent, fair = f["rent"], f["predicted_rent"]
    most, gap = max(rent, fair), rent / fair - 1
    tone = "high" if rent > f["rent_high"] else "low" if rent < f["rent_low"] else "mid"
    said = f"開價比預估的中間值{'高' if gap > 0 else '低'} {abs(gap) * 100:.0f}%" if round(abs(gap) * 100) else "開價和預估的中間值一樣"
    row = lambda name, value: f'<div><p>{name}</p><b>{ui.number(value)} 元</b><i style="width:{value / most * 100:.0f}%"></i></div>'
    return f'<div class="gap {tone}">{row("這間開價", rent)}{row("AI 預估的中間值", fair)}<p class="more">{said}</p></div>'


def look(tour, f, left, right):
    """看一間房源的一步。"""
    stage, number = tour["stage"], f["id"]
    with left:
        _viewer((ROOT / "assets" / "viewer" / "viewer.js").stat().st_mtime)(key="viewer", data={"home": int(number), "photos": store.photos(f)[:PHOTOS]})
    liking_key, save_key = f"like_tour_{number}_{stage}", f"tour_save_{number}"
    with right:
        if stage == KNOWN:
            body, asks, label = about(f) + f'<p class="rent">{ui.number(f["rent"])}<small>元／月</small></p><p class="hidden">你已經看過這間的租金，所以只問喜不喜歡。下一間開始，租金會先藏起來。</p>', "喜歡這間嗎？", "看下一間"
        else:
            steps = "".join(f'<li class="{"on" if i == stage else "was" if i < stage else ""}">{x}</li>' for i, x in enumerate(NAMES))
            price = ['<p class="hidden">租金等一下再告訴你</p>', f'<p class="rent">{ui.number(f["rent"])}<small>元／月</small></p>', price_gap(f)][stage]
            body, asks, label = f'<ol class="stages">{steps}</ol>{about(f)}{price}', ASKS[stage], NEXT[stage]
        st.html(body)
        picked = study.faces(asks, f"tour_{number}_{stage}")
        if stage == len(STAGES) - 1:
            st.checkbox("我想收藏這間", key=save_key)
        final = stage in (KNOWN, len(STAGES) - 1) and tour["at"] == len(tour["homes"]) - 1
        st.button("看結果" if final else label, key="tour_next", type="primary", width="stretch", disabled=picked is None, on_click=forward, args=(tour, f, liking_key, save_key))


def page(df, everything):
    """看房模式。攝影機的元件換位置就會斷線，所以量平常表情和看房都放在同一個欄位。"""
    if not visitor.on():
        st.html('<h1 class="page">看房模式</h1><p>看房模式會記下你的評分，所以要先參加研究。</p>')
        if st.button("看參加說明", key="join"):
            study.consent()
        return
    state = st.session_state
    if "tour" not in state:
        state["tour"] = start(df, everything)
    tour = state["tour"]
    if tour["over"]:
        bar("", "回到找房", leave)
        results(tour, everything)
        return
    if tour["camera"] is None:
        bar("", "先不看", leave)
        ask_camera(tour)
        return
    known, total = tour["first"] is not None, len(tour["homes"])
    count = "先看剛才那一間" if tour["stage"] == KNOWN else f"第 {tour['at'] + (not known)} 間，共 {total - known} 間"
    measured = tour["usual"] or not tour["camera"]
    bar(count if measured else "", "結束體驗", finish, (tour,))
    left, right = st.container(key="tour").columns([2.3, 1], gap="large")
    ask, lens = right.container(key="tour_ask"), right.container(key="tour_lens")
    playing = False
    if tour["camera"]:
        from rentwise import camera, emotion
        watch = state.setdefault("watch", emotion.Watch())
        with lens:
            playing = camera.stream(watch, True)
            if measured:
                camera_note(watch, playing)
            st.button("關閉攝影機" if measured else "不開，只評分", key="camera_off", type="tertiary", on_click=use_camera, args=(tour, False))
        if not tour["usual"] and "until" not in state and (kept := watch.result(USUAL)) and kept["seconds"] >= camera.SECONDS:
            visitor.felt("usual", kept)
            tour["usual"] = True
            st.rerun()
        if not tour["usual"]:
            usual(tour, left, playing)
            return
        if playing:
            watch.resume(part(tour))
    f = store.record(everything[everything["id"] == tour["homes"][tour["at"]]].iloc[0])
    look(tour, f, left, ask)


def leave():
    st.session_state.pop("tour", None)
    st.session_state.pop("watch", None)
    st.query_params.clear()


# ---------- 結果 ----------

def mood(moods, camera):
    """表情寫成一句話。moods 是三步各比平常多幾個百分點。"""
    first, last = moods[0], moods[-1]
    if first is None or last is None:
        return "沒讀到臉" if camera else "沒開攝影機"
    if last - first <= -MOVED:
        return f"知道價格後，開心少了 {first - last:.0f} 個百分點"
    if last - first >= MOVED:
        return f"知道價格後，開心多了 {last - first:.0f} 個百分點"
    return "一直比平常開心" if min(first, last) >= MOVED else "一直比平常不開心" if max(first, last) <= -MOVED else "和平常差不多"


def headline(seen):
    """六間看完的一句結論：只看照片和知道行情後比。"""
    lower = sum(x["likings"][-1] < x["likings"][0] for x in seen)
    higher = sum(x["likings"][-1] > x["likings"][0] for x in seen)
    if lower and higher:
        return f"知道價格後，{lower} 間評價變低，{higher} 間變高"
    return f"知道價格後，{lower} 間評價變低" if lower else f"知道價格後，{higher} 間評價變高" if higher else "知道價格後，評價都沒有變"


def results(tour, everything):
    seen = {n: x for n, x in tour["seen"].items() if len(x["likings"]) == len(STAGES)}
    with st.container(key="tour_done"):
        if not seen:
            st.html("<h1>這次沒有看完任何一間</h1><p>三個步驟都評完，才會有結果。</p>" if tour["homes"] else "<h1>沒有還沒看過的房源了</h1>")
        else:
            rows = ""
            for number, x in seen.items():
                f = store.record(everything[everything["id"] == number].iloc[0])
                gap = f["rent"] / f["predicted_rent"] - 1
                photo = (store.photos(f, "400x300") or [""])[0]
                rows += (f'<tr><td><div><img src="{ui.e(photo)}" alt=""><p>{ui.e(f["district"])}{ui.e(f["kind"])}<small>{ui.number(f["rent"])} 元，比預估{"高" if gap > 0 else "低"} {abs(gap) * 100:.0f}%</small></p></div></td>'
                         + "".join(f'<td><i class="face f{v}"></i><em>{study.FACES[5 - v]}</em></td>' for v in x["likings"]) + f'<td>{mood(x["moods"], tour["camera"])}</td></tr>')
            st.html(f'<h1>{headline(list(seen.values()))}</h1><div class="scroll"><table><tr><th>房源</th><th>只看照片</th><th>知道租金</th><th>知道行情</th><th>表情</th></tr>{rows}</table></div>'
                    '<p class="soft">表情是和你平常的樣子比，不代表真正的心情；評分才是你的答案。</p>')
        with st.container(key="tour_after", horizontal=True):
            st.button("換下一位體驗", key="tour_swap", on_click=study.change_person)
            st.button("看我的紀錄", key="tour_mine", on_click=to_mine)


def to_mine():
    leave()
    st.query_params["page"] = "mine"
