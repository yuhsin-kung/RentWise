"""「你有多懂租？」的畫面。題目和報告在 explore.py，畫在瀏覽器的部分在 assets/explore。

每按一次就回到這裡決定下一個畫面，所以租金在揭曉之前不會傳到瀏覽器。
同意參加表情研究才開鏡頭，而且只在看六間房的時候開。表情只留平均比例，不影響報告。
"""

import time

import streamlit as st

from rentwise import explore, paths, relax, store, ui, visitor
from rentwise.paths import APP_DB, ROOT

FOLDER = ROOT / "assets" / "explore"
COVER = 22567474                    # 開始頁的照片
PHOTOS = 4
FEW = 60                            # 房源比這少的行政區不列，免得選了湊不出題目
SHORTEST = 1                        # 表情至少記到幾秒才存
WATCHED = {"look": "photo", "guess": "guess", "reveal": "reveal"}            # 畫面 → 存檔的名稱
USUAL = "平常"


@st.cache_resource(max_entries=2, show_spinner="正在準備題目")
def pool_of(changed, _everything):
    return explore.ready(_everything)


@st.cache_resource(show_spinner=False)
def component(changed):
    read = lambda name: (FOLDER / name).read_text(encoding="utf-8")
    return st.components.v2.component("explore_game", html='<div class="explore" tabindex="-1"></div>', css=read("explore.css"), js=read("explore.js"), isolate_styles=False)


# ---------- 送到瀏覽器的資料 ----------

def pictures(f, size="1000x"):
    return store.photos(f, size)[:PHOTOS]


def facts(f):
    equipment = [["無電梯", "有電梯"][int(f["lift"])]] + ["有陽台"] * int(f["balc"])
    return [["地點", f["district"]], ["房型", f["kind"]], ["坪數", ui.ping_text(f["ping"])], ["樓層", ui.floor_text(f)], ["步行到捷運站", f"約 {f['walk']} 分鐘" if f["walk"] <= 30 else "超過 30 分鐘"], ["設備", "、".join(equipment)]]


def card(f, pair, side):
    """二選一的一間：比的兩項放大，其他寫一行。沒寫陽台的不提，因為不代表沒有。"""
    said = {"rent": f"{f['rent']:,} 元", "walk": f"約 {f['walk']} 分鐘", "ping": ui.ping_text(f["ping"]), "lift": "有電梯" if f["lift"] else "沒有電梯"}
    keys = [k for k in explore.LABEL if k in pair["type"]]
    others = [f"步行到捷運站{said[k]}" if k == "walk" else said[k] for k in explore.LABEL if k not in keys]
    return {"trade": [{"key": k, "label": explore.LABEL[k], "text": said[k], "value": float(f[k]), "better": pair["wins"][side] == k} for k in keys],
            "floor": f"在 {f['floor_no']:.0f} 樓", "rest": "，".join([f["district"], *others, *(["有陽台"] if f["balc"] else [])])}


def view(S, homes, pool):
    """目前畫面要的資料。homes 是以編號為索引的房源。"""
    stage, out = S["stage"], {"stage": S["stage"], "turn": S["turn"], "who": visitor.shelf() or ""}
    if stage == "start":
        cover = homes.loc[COVER] if COVER in homes.index else pool.iloc[0] if len(pool) else None
        return {**out, "photo": pictures(cover)[0] if cover is not None else "", "enough": len(pool) > 0}
    if stage == "needs":
        areas = pool["district"].value_counts()
        return {**out, "needs": S["needs"], "names": explore.NAMES, "range": explore.RANGE, "usual": explore.USUAL, "step": explore.STEP,
                "cities": [[x for x, (city, _) in relax.areas().items() if city == name and areas.get(x, 0) >= FEW] for name in store.CITIES]}
    if stage in WATCHED:
        f = homes.loc[S["homes"][S["at"]]]
        later = homes.loc[S["homes"][S["at"] + 1]] if S["at"] + 1 < len(S["homes"]) else None
        out |= {"at": S["at"], "of": len(S["homes"]), "photos": pictures(f), "small": pictures(f, "300x"), "next": pictures(later) if later is not None else [], "facts": facts(f) if stage != "look" else [], "range": explore.RANGE[f["kind"]], "step": explore.STEP}
        if stage == "reveal":
            out |= {"guess": S["guess"], "rent": int(f["rent"]), "fair": int(f["predicted_rent"]), "low": int(f["rent_low"]), "high": int(f["rent_high"]), "close": bool(abs(S["guess"] - f["rent"]) <= f["rent"] * explore.CLOSE), "aid": bool(f.get("can_subsidy") == 1)}
        return out
    if stage == "duel":
        p = S["pairs"][S["at"]]
        return {**out, "at": S["at"], "of": max(len(S["pairs"]), len(explore.TYPES) + 1), "over": p["over"], "again": p["again"], "budget": S["needs"]["budget"], "closed": S["asked_camera"] and not S["at"], "cards": [card(homes.loc[n], p, i) for i, n in enumerate(p["homes"])]}
    if stage == "recall":
        i = S["recall"][S["at"]]["at"]
        f = homes.loc[S["homes"][i]]
        return {**out, "at": S["at"], "of": len(S["recall"]), "photo": pictures(f)[0], "guess": S["answers"][i]["guess"], "rent": int(f["rent"]), "feels": explore.FEELS}
    if stage == "report":
        return {**out, **S["report"], "camera": S.get("camera"), "recording": visitor.on(), "listed": bool(visitor.on() and visitor.plan())}
    return out


# ---------- 表情 ----------

def part(S):
    return f"explore:{S['at']}:{S['stage']}"


def keep_mood(S, number):
    """這個畫面看完，把這一段的表情平均存起來。"""
    watch = st.session_state.get("watch")
    if not S["join"] or not watch:
        return
    watch.stop()
    kept = watch.result(part(S))
    if kept and kept["seconds"] >= SHORTEST:
        S.setdefault("moods", {})[S["at"], S["stage"]] = kept["shares"]
        visitor.explore_felt(S["run"], WATCHED[S["stage"]], kept, number)


def changes(S):
    """每一間揭曉後，表情比例和揭曉前差幾個百分點。揭曉前沒讀到就和平常比。"""
    felt, out = S.get("moods", {}), {}
    for i in range(len(S["answers"])):
        before, after = felt.get((i, "guess"), felt.get("usual")), felt.get((i, "reveal"))
        if before is not None and after is not None:
            out[i] = float(abs(after - before).sum() * 50)          # 一種變多，另一種就變少，所以除以 2
    return out


def close_camera(S):
    """按了關閉鏡頭。已經記下的統計留著，之後不再讀。"""
    S["join"], S["stopped"] = False, True
    st.session_state.pop("until", None)
    if watch := st.session_state.get("watch"):
        watch.stop()
    if S["stage"] == "usual":
        explore.move(S, "look")


# ---------- 按了之後 ----------

def go(S, stage):
    explore.move(S, stage)
    if S["join"] and stage in WATCHED and (watch := st.session_state.get("watch")):
        watch.start(part(S))


def begin(S, pool):
    explore.begin(S, pool, visitor.seen() if visitor.who() else set())
    if not S["homes"]:
        return go(S, "start")
    S["run"] = visitor.explore_start(S["needs"], S["join"])
    go(S, "usual" if S["join"] else "look")


def next_duel(S, pool, homes):
    if explore.ask(S, pool):
        return go(S, "duel")
    S["at"] = 0
    if S["asked_camera"]:
        S["recall"] = explore.moments(S, changes(S))
        return go(S, "recall")
    finish(S, homes)


def finish(S, homes):
    explore.move(S, "report")
    S["report"], S["camera"] = explore.report(S, homes), explore.camera(S, homes, changes(S))
    visitor.explore_update(S.get("run"), done=True, seconds=S["seconds"], swaps=S["swaps"])


def number_in(value, low, high):
    return type(value) in (int, float) and low <= value <= high


def act(S, sent, pool, homes):
    """瀏覽器送來一個動作。不是目前這個畫面的（例如連按兩下）就不理。"""
    if not isinstance(sent, dict) or sent.get("turn") != S["turn"]:
        return
    do, stage, value = sent.get("do"), S["stage"], sent.get("value")
    if stage == "start" and do == "go":
        go(S, "needs")
    elif stage == "needs" and do == "go" and isinstance(value, dict) and (needs := explore.clean(value)):
        S["needs"] = needs
        if can_watch():
            go(S, "consent")
        else:
            S["asked_camera"] = False
            begin(S, pool)
    elif stage == "consent" and do == "go" and isinstance(value, bool):
        S["join"] = S["asked_camera"] = value
        begin(S, pool)
    elif stage == "look" and do == "swap":
        old = S["homes"][S["at"]]
        if found := explore.another(pool, S["needs"], S["used"], old, explore.random):
            S["used"].add(found)
            S["homes"][S["at"]], S["swaps"] = found, S["swaps"] + 1
            go(S, "look")
    elif stage == "look" and do == "go" and value in (0, 1, 2):
        keep_mood(S, S["homes"][S["at"]])
        S["like"] = int(value)
        go(S, "guess")
    elif stage == "guess" and do == "go" and number_in(value, *explore.RANGE[S["needs"]["kind"]]):
        keep_mood(S, S["homes"][S["at"]])
        S["guess"] = int(value)
        go(S, "reveal")
    elif stage == "reveal" and do == "go" and value in (0, 1, 2):
        number = S["homes"][S["at"]]
        keep_mood(S, number)
        f = homes.loc[number]
        S["answers"].append({"id": number, "like": S["like"], "guess": S["guess"], "want": int(value)})
        visitor.explore_add("explore_homes", S.get("run"), position=S["at"] + 1, listing_id=number, rent=int(f["rent"]), fair=int(f["predicted_rent"]), low=int(f["rent_low"]), high=int(f["rent_high"]), liked=S["like"], guess=S["guess"], want=int(value))
        S["at"] += 1
        if S["at"] < len(S["homes"]):
            return go(S, "look")
        S["at"], S["join"] = 0, False                    # 六間看完就關鏡頭
        next_duel(S, pool, homes)
    elif stage == "duel" and do == "go" and (value is None or type(value) is int and value in (0, 1)):
        p = explore.choose(S, value)
        visitor.explore_add("explore_duels", S.get("run"), position=S["at"], first=p["type"][0], second=p["type"][1], left_id=p["homes"][0], right_id=p["homes"][1], won=p["win"], picked=p["home"], over_budget=int(p["over"]), again=int(p["again"]))
        next_duel(S, pool, homes)
    elif stage == "recall" and do == "go" and (value is None or value in explore.FEELS):
        now = S["recall"][S["at"]]
        now["feel"] = value
        visitor.explore_recalled(S.get("run"), now["at"] + 1, value, now["why"])
        S["at"] += 1
        if S["at"] < len(S["recall"]):
            go(S, "recall")
        else:
            finish(S, homes)
    elif stage == "report" and do == "note" and isinstance(value, dict):
        note(S, value)
    elif stage == "report" and do == "again":
        st.session_state["explore"] = {**explore.new(), "turn": S["turn"] + 1, "stage": "needs", "needs": S["needs"], "since": time.monotonic()}


def note(S, value):
    """報告上的回饋：符不符合、可能的傾向對不對、最後的條件、有沒有套用。"""
    keys = {r["key"] for r in S["report"]["rows"]}
    marks = {k: v for k, v in (value.get("marks") or {}).items() if k in keys and v in relax.IMPORTANCE}
    confirmed = {k: v for k, v in (value.get("confirmed") or {}).items() if k in explore.NAMES and isinstance(v, bool)}
    fits = value.get("fits")
    more = {"fits": fits} if type(fits) is int and 1 <= fits <= 5 else {}
    visitor.explore_update(S.get("run"), applied=value.get("applied") is True, marks=marks, confirmed=confirmed, **more)


# ---------- 畫面 ----------

def can_watch():
    """有參加研究、表情模型也下載了，才問要不要開鏡頭。"""
    if not visitor.on():
        return False
    from rentwise import emotion
    return emotion.ready()


@st.fragment(run_every=1)
def seen_face(watch, playing):
    st.html(f'<p>{"請在瀏覽器允許使用攝影機" if not playing else "攝影機使用中" if watch.live() is not None else "沒有偵測到臉，請面向螢幕或調亮正面光線"}</p>')


def lens(S):
    """鏡頭。看房時不顯示自己的畫面，免得分心，只寫鏡頭開著。"""
    from rentwise import camera, emotion
    watch = st.session_state.setdefault("watch", emotion.Watch())
    with st.container(key="explore_lens"):
        playing = camera.stream(watch, True)
        with st.container(key="explore_eye", horizontal=True, vertical_alignment="center"):
            seen_face(watch, playing)
            st.button("不開鏡頭，繼續挑戰" if S["stage"] == "usual" else "關閉攝影機", key="explore_off", type="tertiary", on_click=close_camera, args=(S,))
    return watch, playing


def usual(S, watch, playing):
    """先記 5 秒平常的表情，之後才有得比。"""
    from rentwise import camera
    if "until" not in st.session_state and (kept := watch.result(USUAL)) and kept["seconds"] >= camera.SECONDS:
        S.setdefault("moods", {})["usual"] = kept["shares"]
        visitor.explore_felt(S["run"], "usual", kept)
        go(S, "look")
        st.rerun()
    with st.container(key="explore_usual"):
        st.html("<h1>請自然看著螢幕 5 秒</h1><p>接下來會用這段平常的表情做比較，不需要刻意微笑。</p>")
        st.button("開始 5 秒記錄", key="explore_usual_go", type="primary", disabled=not playing or "until" in st.session_state, on_click=camera.record, args=(watch, USUAL, camera.SECONDS))
        waiting(watch, playing)


@st.fragment(run_every=.4)
def waiting(watch, playing):
    from rentwise import camera
    camera.countdown(watch, playing)


def page(df, everything):
    state = st.session_state
    S = state.setdefault("explore", explore.new())
    whole = pool_of((store.version(APP_DB), len(everything)), everything)
    pool, homes = whole[whole["id"].isin(df["id"])], whole.set_index("id", drop=False)

    def done():
        act(state["explore"], state["explore_game"].get("act"), pool, homes)

    if S["join"] and S["stage"] in ("usual", *WATCHED):
        watch, playing = lens(S)
        if S["stage"] == "usual":
            return usual(S, watch, playing)
        if playing:
            watch.resume(part(S))
    elif "watch" in state and "tour" not in state:
        state.pop("watch").stop()
    changed = max(x.stat().st_mtime for x in FOLDER.iterdir())
    component(changed)(data=view(S, homes, pool), key="explore_game", height="content", on_act_change=done)
