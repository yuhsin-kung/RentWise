"""RentWise 租得懂。執行：uv run streamlit run app.py"""

from contextlib import contextmanager
from datetime import datetime
from functools import partial

import streamlit as st

from rentwise import advise, alive, board, checklist, compare, costs, explain, favorites, location, market, paths, predict, pulse, quiz, recommend, relax, rent_map, risk, risk_ai, roommates, showcase, similar, social_housing, store, subsidy, transit, ui, visitor
from rentwise.paths import APP_DB, MODEL_FILE, ROOT

PAGE = 12
ANY, WALKS, PINGS = relax.ANY, relax.WALKS, relax.PINGS
BACK = {"saved": "回到收藏", "market": "回到行情", "match": "回到推薦結果"}
PRICES = [(0, 8000), (8000, 12_000), (12_000, 18_000), (18_000, 30_000)]     # 租金常用價位


@st.cache_resource(max_entries=1, show_spinner="正在載入房源")
def listings(changed):
    return store.ready(APP_DB)


@st.cache_resource(max_entries=20, show_spinner=False)
def commutes(changed, place, _df):
    return transit.commute(_df, place)


def with_commute(df, changed):
    """有選目的地時，附上每一間的通勤時間。"""
    place = (picked("to") or [ANY])[0]
    if place not in transit.places():
        return df
    return df.assign(**commutes(changed, place, df), commute_to=transit.short(place))


@st.cache_resource(max_entries=8, show_spinner="正在依你的費用設定重新計算")
def own_costs(changed, settings):
    """改過費用設定才需要。搜尋、找房健檢和推薦共用這一份，換學校、預算或條件時不用再算。"""
    return store.with_costs(listings(changed), dict(settings))


def with_own_costs(df, settings):
    """把每月總支出換成使用者的費用設定。沒改過就用整理好的，不重算。"""
    if settings == costs.USUAL:
        return df
    own = own_costs(store.version(APP_DB), tuple(settings.items()))
    return df.drop(columns=[x for x in store.OWN if x in df]).join(own)


def uses_total():
    """目前的搜尋有沒有用到每月總支出。沒用到就不必重算。"""
    return total_limit() is not None or store.CHEAPEST in picked("sort")


def cost_basis(settings):
    """每月總支出用什麼算的，改過設定就附上改回一般用量的連結。"""
    return ui.cost_basis(costs.basis(settings), ui.link({k: v for k, v in params().items() if k not in (*costs.KEYS, "n")}) if settings != costs.USUAL else "")


@st.cache_resource(max_entries=4, show_spinner=False)
def on_show(changed, place, away, _df):
    """每次點擊都重新篩兩萬間會拖慢畫面，條件一樣就用上次的。"""
    return alive.still_here(_df, dict(away))


@st.cache_resource(max_entries=4, show_spinner=False)
def same_homes(changed, away, _df):
    """疑似同一間的刊登。整份算一次約一秒，之後直接用。"""
    return relax.alike(_df)


@st.cache_resource(max_entries=1, show_spinner=False)
def model(changed):
    return predict.load_model(MODEL_FILE)


def rating_of(f, bundle):
    return predict.rate(f["rent"], f["predicted_rent"], f["kind"], bundle["bands"], f["social_housing"])


@st.cache_resource(show_spinner=False)
def listener(changed):
    return st.components.v2.component("card_actions", html="<span hidden></span>", js=(ROOT / "assets" / "actions" / "actions.js").read_text(encoding="utf-8"),
                                      isolate_styles=False)


def card_actions(df):
    """讓卡片上的愛心和比較鈕有作用。"""
    def done():
        sent = st.session_state["actions"]
        if sent.get("load") is not None and not favorites.ready():       # 示範版：瀏覽器交來這位訪客的收藏
            favorites.restore(sent["load"])
        message = favorites.act(sent.get("act"), df)
        if message:
            st.toast(message)

    with st.container(key="actions_box"):
        listener((ROOT / "assets" / "actions" / "actions.js").stat().st_mtime)(
            key="actions", data={"demo": paths.DEMO, "saved": favorites.for_browser()}, on_act_change=done, on_load_change=done)


@st.cache_resource(show_spinner=False)
def recent(changed):
    return st.components.v2.component("recent_homes", html='<div class="recent"></div>', js=(ROOT / "assets" / "recent" / "recent.js").read_text(encoding="utf-8"), isolate_styles=False)


def recent_homes(seen=None, most=5):
    """最近看過的房源，只存在瀏覽器。seen：正在看的這一間，記下來就好；沒給就畫出清單。"""
    about = {"id": int(seen["id"]), "title": ui.title_of(seen), "rent": int(seen["rent"]), "about": f"{seen['district']}・{seen['kind']}", "photo": (store.photos(seen, "400x300") or [""])[0]} if seen else None
    with st.container(key="recent_seen" if seen else "recent_box"):
        recent((ROOT / "assets" / "recent" / "recent.js").stat().st_mtime)(
            key="recent_seen_at" if seen else "recent", data={"who": visitor.shelf(), "seen": about, "most": most, "query": ui.link({k: v for k, v in params().items() if k not in ("id", "n")})[1:]})


def params():
    return {k: st.query_params.get_all(k) for k in st.query_params}


def picked(key):
    """目前選了什麼。第一次開頁時元件還沒建立，先看網址。"""
    value = st.session_state[key] if key in st.session_state else st.query_params.get_all(key)
    return [value] if isinstance(value, str) else list(value or [])


def short(names, unit):
    """選單按鈕上的文字。"""
    return ANY if not names else names[0] if len(names) == 1 else f"{names[0]}等 {len(names)} {unit}"


def rent_label():
    """租金按鈕上的文字。"""
    try:
        low, high = st.session_state.get("rent") or [int(float(x)) for x in st.query_params.get_all("rent")]
    except ValueError:
        return ANY
    if high >= store.RENT_MAX:
        return f"{low:,} 元以上" if low > 0 else ANY
    return f"{low:,}～{high:,} 元" if low > 0 else f"{high:,} 元以下"


def total_limit():
    """每月總支出上限，沒設定是 None。"""
    try:
        value = int(float((picked_value("total") or [store.RENT_MAX])[0]))
    except ValueError:
        return None
    return value if store.TOTAL_MIN <= value < store.RENT_MAX else None


def picked_value(key):
    return [st.session_state[key]] if key in st.session_state else st.query_params.get_all(key)


def money_label():
    """第三格按鈕上的文字：租金和總支出，有設定的才寫。"""
    rent, total = rent_label(), total_limit()
    if total is None:
        return rent
    return f"總支出 {total:,} 元以下" if rent == ANY else f"{rent}，總支出 {total:,} 元以下"


def target_label():
    place = (picked("to") or [ANY])[0]
    if place not in transit.places():
        return ANY
    within = (picked("within") or [ANY])[0]
    return transit.short(place) + (f"，{within}" if within in transit.STEPS else "")


SCHOOL, STOP = "學校", "捷運站"


def go_to(key):
    """選了學校或車站就寫進網址；再點一次是取消。"""
    place, chosen = st.session_state[key], st.session_state[key] in transit.places()
    if chosen:
        st.query_params["to"] = place
    else:
        st.query_params.pop("to", None)
    if st.session_state.get("sort", store.FULLEST) in (store.FULLEST, store.CLOSEST):       # 自己選過別種排序的不動
        st.session_state["sort"] = store.CLOSEST if chosen else store.FULLEST


def target_input():
    """學校和捷運站分開選，兩個只會有一個。選了什麼以網址為準。"""
    place = (picked("to") or [ANY])[0]
    place = place if place in transit.places() else None
    state = st.session_state
    state.setdefault("by", STOP if place and place not in transit.SCHOOLS else SCHOOL)
    by = st.segmented_control("通勤目的地：選擇學校或捷運站，查看每間房源的通勤時間", [SCHOOL, STOP], key="by", required=True)
    if by == SCHOOL:
        school = place if place in transit.SCHOOLS else None
        state["school_quick"], state["school"] = school if school in transit.popular() else None, school
        st.pills("常用學校", transit.popular(), format_func=lambda x: transit.short(x).removesuffix("外雙溪校區"), key="school_quick", on_change=go_to, args=("school_quick",))
        st.selectbox("其他學校", list(transit.SCHOOLS), key="school", placeholder="輸入校名", on_change=go_to, args=("school",))
    else:
        lines = transit.lines()
        if place and place not in transit.SCHOOLS and place not in lines.get(state.get("line"), []):
            state["line"] = next((name for name, stops in lines.items() if place in stops), None)
        line = st.pills("路線", list(lines), key="line")
        if line:
            state["stop"] = place if place in lines[line] else None
            st.pills("車站", lines[line], format_func=lambda x: x.removeprefix("捷運").removesuffix("站"), key="stop", on_change=go_to, args=("stop",))
    return place or ANY


def budget_input(box):
    return box.number_input("每月住房總預算（元）", 3000, 200_000, advise.BUDGET, 500, key="budget", help="包含房租、管理費、水電、瓦斯和網路，和只計算房租的「月租上限」不同。合租整層時，請填寫你個人的預算。", bind="query-params")


def aid_input(box):
    return box.checkbox("預計申請租補，以扣除補貼後的金額比較", key="aid", help="暫以單身且未滿 40 歲者的最高補貼金額試算，實際金額以審查結果為準。", bind="query-params")


def set_rent(low, high):
    st.session_state["rent"] = (low, high)


def map_near():
    """地圖上拉到幾公里。滑桿排在搜尋條件下面，但條件旁的間數要先知道。"""
    try:
        near = float((picked_value("near") or [rent_map.NEAR])[0])
    except (TypeError, ValueError):
        return rent_map.NEAR
    return min(rent_map.FARTHEST, max(rent_map.NEAREST, near)) if near == near else rent_map.NEAR


def in_view(df):
    """間數要從哪些房源裡數：看地圖而且選了地點時，只數範圍內的，才會和下面列的一樣。"""
    place = (picked("to") or [None])[0]
    if (picked("view") or [LIST])[0] != MAP or place not in transit.places():
        return df
    return df[rent_map.away(df, place) <= map_near()]


def typed():
    """搜尋框打的字，太長就截掉。"""
    return " ".join(str((picked_value("q") or [""])[0] or "").split())[:40]


plain_text = lambda x: x.replace("臺", "台").lower()


@st.cache_resource(max_entries=30, show_spinner=False)
def with_words(changed, place, away, words, _df):
    """標題、地址、捷運站或描述裡有這些字的房源；空格分開的每一個詞都要有。"""
    keep = _df["rent"].notna()
    texts = [_df[c].fillna("").str.replace("臺", "台").str.lower() for c in ("title", "address", "road", "metro", "walk_station", "description") if c in _df]
    for word in plain_text(words).split():
        has = keep & False
        for text in texts:
            has |= text.str.contains(word, regex=False)
        keep &= has
    return _df[keep]


def meant_place(words):
    """打的字其實是學校或捷運站時，建議改用通勤時間找。"""
    name = plain_text(words).removesuffix("站")
    return next((x for x in transit.places() if name and name in (plain_text(x), plain_text(transit.short(x)), plain_text(x).removeprefix("捷運").removesuffix("站"), *plain_text(x).rstrip("）").split("（"))), None)


def place_label(where):
    """第一格按鈕上的文字：搜尋的字和地區，有設定的才寫。"""
    area = short(picked("district"), "區") if picked("district") else (where or [ANY])[0]
    return area if not typed() else f"「{typed()}」" + ("" if area == ANY else f"，{area}")


# 篩選面板裡的分類。同一個條件在外面那排也有，兩邊會一起變
GROUPS = {"money": ("可申請租補", "低於預估範圍", "近期降價"), "way": ("近捷運",), "room": ("有電梯", "有陽台", "有洗衣機", "有對外窗"), "life": ("可養寵物", "可開伙"), "state": ("今日新上架", "近三天上架")}


def keep_wants():
    """常用條件寫進網址。不用 bind：它會把畫面上的字寫進去，日期一換，分享出去的連結就失效。"""
    if chosen := st.session_state["want"]:
        st.query_params["want"] = list(chosen)
    else:
        st.query_params.pop("want", None)


def want_group(title, group, name):
    """面板裡的一類條件，選了就同步到外面那一排。name：條件在畫面上的名稱。"""
    names, key = GROUPS[group], f"want_{group}"

    def sync():
        now = [x for x in picked("want") if x not in names] + list(st.session_state[key] or [])
        st.session_state["want"] = [x for x in store.WANTS if x in now]
        keep_wants()

    st.session_state[key] = [x for x in names if x in picked("want")]
    st.pills(title, names, selection_mode="multi", format_func=name, key=key, on_change=sync)


def clear_filters():
    """清掉面板裡的條件；地點、房型和租金在外面，不動。"""
    for key in ("walk", "ping", "floor"):
        st.session_state[key] = ANY
    for key in ("want", "station", "mates", "avoid"):
        st.session_state[key] = []
    keep_wants()


def filters(df, pool):
    """搜尋條件。都綁在網址上，換頁和看完詳細頁回來條件還在。pool：先用關鍵字篩過的房源，間數從這裡數。"""
    bound = {"bind": "query-params"}
    with st.container(key="search"):
        a, b, c, d = st.columns(4)
        where = [x for x in picked("city") if x != ANY]
        with a.popover(place_label(where), key="place_box", width="stretch"):
            st.text_input("路名、社區或學校", key="q", max_chars=40, placeholder="例如 羅斯福路、師大", **bound)
            city = st.segmented_control("縣市", [ANY, *store.CITIES], default=ANY, key="city", required=True, **bound)
            city = None if city == ANY else city
            areas = (df["district"] if city is None else df.loc[df["city"] == city, "district"]).value_counts().index.tolist()
            districts = st.pills("租屋地區（可複選）", areas, selection_mode="multi", key="district", **bound)
        with b.popover(short(picked("kind"), "種"), key="kind_box", width="stretch"):
            kinds = st.pills("房型（可複選）", store.KINDS, selection_mode="multi", key="kind", **bound)
        with c.popover(money_label(), key="rent_box", width="stretch"):
            bars = st.empty()
            rent = st.slider("月租上限", 0, store.RENT_MAX, (0, store.RENT_MAX), store.RENT_STEP, format="localized", key="rent", help="月租只計算房租，不含其他費用。滑到最右側即可取消上限。", **bound)
            with st.container(key="prices", horizontal=True):
                for low, high in PRICES:
                    st.button(f"{low:,}～{high:,}" if low else f"{high:,} 以下", key=f"price_{high}", on_click=set_rent, args=(low, high))
            limit = st.slider("每月總支出上限", store.TOTAL_MIN, store.RENT_MAX, store.RENT_MAX, store.TOTAL_STEP, format="localized", key="total",
                              help="總支出另估管理費、水電、瓦斯和網路。滑到最右側即可取消上限。", **bound)
            st.html(cost_basis(cost_settings()))
            total = limit if limit < store.RENT_MAX else None
        with d.popover(target_label(), key="target_box", width="stretch"):
            to = target_input()
            within = st.selectbox("通勤時間", [ANY, *transit.STEPS], key="within", disabled=to == ANY, **bound)
            st.caption("通勤時間為估算，包含步行、等車與轉乘，部分路段以公車或 YouBike 的平均速度計算。實際時間請以地圖為準。")
    with st.container(key="quick", horizontal=True, vertical_alignment="center"):
        day = store.until(df)
        name = lambda x: store.called(x, day)
        st.session_state["want"] = [x for x in store.WANTS if x in picked("want")]          # 每次都放回去，日期換了、按鈕的字變了，選過的才不會不見
        wants = st.pills("必要條件", list(store.WANTS), selection_mode="multi", format_func=name, key="want", label_visibility="collapsed", on_change=keep_wants)
        extra = [x for k in ("walk", "ping", "floor") for x in picked(k) if x != ANY] + [x for k in ("want", "station", "mates", "avoid") for x in picked(k)]
        # 文字固定，選了幾個用樣式寫：文字一變，Streamlit 會當成新的面板而關掉
        with st.popover("更多條件", key="more_box", on_change="rerun"):
            with st.container(key="sheet"):
                want_group("租金和補貼", "money", name)
                want_group("交通", "way", name)
                left, right = st.columns(2)
                walk_to = f"步行至{to.removeprefix('捷運')}" if to in transit.places() and to not in transit.SCHOOLS else "步行至捷運站"
                walk = left.selectbox(walk_to, list(WALKS), key="walk", **bound)
                stations = right.multiselect("捷運站", sorted(df["walk_station"].dropna().unique()), key="station", placeholder=ANY, **bound)
                want_group("房屋設備", "room", name)
                left, right = st.columns(2)
                ping = left.selectbox("坪數", list(PINGS), key="ping", **bound)
                floor = right.selectbox("樓層", [ANY, *store.FLOORS], key="floor", **bound)
                want_group("生活需求", "life", name)
                mates = st.pills("目前的室友", roommates.GROUPS, selection_mode="multi", key="mates", **bound)
                st.caption("室友資訊主要適用於雅房和分租套房。選擇後，會排除未提供室友資料的房源。")
                want_group("刊登狀態", "state", name)
                avoids = st.pills("排除條件", list(store.AVOIDS), selection_mode="multi", key="avoid", **bound)
            with st.container(key="sheet_end", horizontal=True, vertical_alignment="center"):
                st.button("清除這些條件", key="more_clear", on_click=clear_filters)
                done = st.empty()
    chosen = dict(city=city, districts=districts, kinds=kinds, rent=rent, stations=stations, walk_minutes=WALKS[walk], min_ping=PINGS[ping], floor=None if floor == ANY else floor,
                  wants=wants, avoids=avoids, mates=mates, total=total, within=transit.STEPS.get(within) if to != ANY else None)
    here = in_view(pool)
    left = store.counts(here, chosen)
    bars.html(ui.rent_bars(*store.rent_bars(here, chosen), rent))
    done.button(f"看 {int(store.match(here, **chosen).sum()):,} 間", key="more_done", type="primary", width="stretch", on_click=lambda: st.session_state.update(more_box=False))
    in_order = lambda group, names: [left[group].get(x, 0) for x in names]
    st.html(ui.tallies({"want": in_order("wants", store.WANTS), **{f"want_{k}": in_order("wants", names) for k, names in GROUPS.items()}, "avoid": in_order("avoids", store.AVOIDS), "kind": in_order("kinds", store.KINDS),
                        "district": in_order("districts", areas), "mates": in_order("mates", roommates.GROUPS)}))
    st.html(ui.picked_count(len(extra)))
    hidden = [("q", None, f"「{typed()}」")] * bool(typed()) + [("city", city, city)] * bool(city) + [("district", x, x) for x in districts] + [("kind", x, x) for x in kinds]
    hidden += [("rent", None, rent_label())] * (rent != (0, store.RENT_MAX))
    hidden += [("total", None, f"每月總支出 {total or 0:,} 元以下")] * (total is not None)
    hidden += [("to", None, f"到{transit.short(to)}{'' if within == ANY else ' ' + within}")] * (to != ANY)
    hidden += [("mates", x, f"室友{x}") for x in mates] + [("station", x, f"{x}站") for x in stations] + [("avoid", x, f"排除{x}") for x in avoids]
    hidden += [("walk", walk, f"{walk_to} {walk}")] * (walk != ANY) + [("ping", ping, ping)] * (ping != ANY) + [("floor", floor, floor)] * (floor != ANY)
    if wants or hidden:
        st.html(ui.chips(params(), hidden))
    return chosen


def shown_count(chosen):
    """目前要列幾間。換條件就回到第一批；從詳細頁回來則沿用網址上的數量。"""
    text = st.query_params.get("n", "")
    count = int(text) if text.isdecimal() and len(text) < 5 else PAGE
    previous = st.session_state.get("chosen")
    if previous is not None and previous != chosen:
        st.query_params.pop("n", None)
        count = PAGE
    st.session_state["chosen"] = chosen
    return max(PAGE, min(count, 240))


LIST, MAP = "清單", "地圖"


@st.fragment
def map_section(found, place, chosen, bundle, near):
    """只有這一塊會在點地圖時重跑，搜尋條件不動。"""
    data = rent_map.payload(found, place, chosen["districts"], near)
    st.html(ui.map_legend({x[4] for x in data["points"]}))
    left, right = st.columns([2.2, 1], gap="medium")
    with left:
        picked = rent_map.show(data, key="map")
        st.caption(rent_map.explain(place, int(found["lat"].isna().sum())))
    kept, here = favorites.saved(), params()
    side = [n for n, x in kept.items() if x["compared"]]
    item = lambda f: ui.spot(f, rating_of(f, bundle), ui.link(here, id=f["id"]), quiz.why(f, place), f["id"] in kept, f["id"] in side, compare.warnings_of(f), f["id"] in picked)
    order = found.sort_values(["commute", "rent"] if place else ["walk_m", "rent"], na_position="last")
    lines = lambda rows: [item(store.record(x)) for _, x in rows.head(rent_map.LISTED).iterrows()]
    with right.container(key="side", height=680, border=False):
        hit = order["id"].isin(picked)
        name = transit.short(place) if place else "捷運站"
        st.html((ui.spots(f"你選取的房源（{int(hit.sum())} 間）", lines(order[hit].sort_values("rent"))).replace('class="spots"', 'class="spots picks"') if hit.any() else "")
                + ui.spots("附近其他房源" if hit.any() else f"離{name}最近的房源", lines(order[~hit])) + ui.spot_bar(len(side), ui.link(here, id=None, page="saved")))


def radius_input(name):
    """離學校或捷運站多遠以內。綁在網址上，看完詳細頁回來還在。"""
    with st.container(key="radius", horizontal=True, vertical_alignment="center"):
        st.html(f"<b>{ui.e(name)}搜尋半徑</b>", width="content")
        near = st.slider(f"離{name}幾公里以內", rent_map.NEAREST, rent_map.FARTHEST, rent_map.NEAR, rent_map.STEP, format="%.1f 公里", key="near", label_visibility="collapsed", width=300, bind="query-params")
        st.html(f"<b>{near:g} 公里</b> {rent_map.far(near)}", width="content")
    return near


def sorts():
    """可以用的排序。沒選目的地就沒有通勤時間可排；選了就預設用它，近的排前面。"""
    return [x for x in store.SORTS if x != store.CLOSEST or target_label() != ANY]


def compare_tray(df, kept, here):
    """清單下方固定的比較列，邊找邊挑，不用先進收藏頁。"""
    side = [n for n, x in kept.items() if x["compared"]]
    lines = {x["id"]: store.record(x) for _, x in df[df["id"].isin(side)].iterrows()}
    name = lambda n: f"{lines[n]['district']} {lines[n]['rent']:,} 元" if n in lines else "已下架的房源"
    st.html(ui.tray([(n, name(n)) for n in side], ui.link(here, id=None, n=None, page="saved"), favorites.MOST))


def search_page(df, bundle, updated):
    on_map = st.query_params.get("view") == MAP
    if not on_map:
        st.html(ui.hero(len(df), int(df["below_market"].sum()), ui.link({}, want="低於預估範圍")))
    words, everything = typed(), df
    df = with_words(store.version(APP_DB), tuple(picked("to") or ()), tuple(alive.gone().items()), words, df) if words else df
    settings, budget = cost_settings(), own_budget()
    if uses_total() or budget is not None:
        df = with_own_costs(df, settings)
    if on_map and picked("to"):
        st.html(ui.fold())
    chosen = filters(everything, df)
    if words and not picked("to") and (guess := meant_place(words)):
        st.html(f'<p class="hint">想查看到{ui.e(transit.short(guess))}的通勤時間？<a href="{ui.e(ui.link(params(), q=None, to=guess))}">改用通勤時間找</a></p>')
    with st.container(key="bar", horizontal=True, vertical_alignment="center", horizontal_alignment="distribute"):
        total = st.empty()
        view = st.segmented_control("顯示方式", [LIST, MAP], default=LIST, key="view", label_visibility="collapsed", required=True, bind="query-params")
        sort = store.NEWEST if on_map else st.selectbox("排序", sorts(), index=len(sorts()) - 1 if store.CLOSEST in sorts() else 0, key="sort", label_visibility="collapsed", width=210, bind="query-params")
    place = (picked("to") or [None])[0]
    place = place if place in transit.places() else None
    if study := research():
        study.searched(chosen, place, words)
    by_total = chosen["total"] is not None or sort == store.CHEAPEST or budget is not None          # 設定過總預算的也要看得到總支出
    if by_total:
        st.html(cost_basis(settings))
    if view == MAP and not place and not chosen["districts"]:
        total.html(ui.count(int(store.match(df, **chosen).sum()), updated=updated))
        st.html(ui.map_start(params(), [(x, transit.short(x).removesuffix("外雙溪校區")) for x in transit.popular()]) + ui.footer(updated))
        return
    found, near, where = store.search(df, **chosen, sort=sort), rent_map.NEAR, ""
    if view == MAP and place:
        name = transit.short(place).removesuffix("外雙溪校區")
        near = radius_input(name)
        found = found[rent_map.away(found, place) <= near]
        where = f"{name} {near:g} 公里內" + (f"、{chosen['within']} 分鐘內" if chosen["within"] else "")
    total.html(ui.count(len(found), where, updated))
    if sort == store.BELOW or "低於預估範圍" in chosen["wants"]:
        st.caption("以下房源的開價低於預估範圍。開價較低，也可能有額外費用或承租限制，建議看房前先確認。")
    here = params()
    then = relax.before(here)
    if then is not None and (changes := relax.differences(here, then, store.until(everything))):
        st.html(ui.relaxed(changes, ui.link({**then, **{k: v for k, v in here.items() if k in costs.KEYS}})))
    if len(found) < relax.ENOUGH and not where and len(relax.said(here)) > 1:         # 地圖有自己的範圍，那邊拉大範圍就好
        st.html(ui.ask_relax(ui.link(here, id=None, n=None, page="fix"), few=len(found)))
        if found.empty:
            return
    if found.empty:
        st.html(ui.nothing(params(), "可以加大搜尋半徑，或" if where else "可以調整租金範圍、增加行政區，或"))
        return
    if view == MAP:
        map_section(found, place, chosen, bundle, near)
        st.html(ui.footer(updated))
        return
    others = {}
    if then is not None:            # 從找房健檢過來的，疑似同一間的合併成一張卡片，間數才會和剛才看到的一樣
        same = same_homes(store.version(APP_DB), tuple(alive.gone().items()), everything).reindex(found.index)
        first = ~same.duplicated()
        for number, (_, line) in zip(same[~first], found[~first].iterrows()):
            others.setdefault(number, []).append(store.record(line))
        found, same = found[first], same[first]
        total.html(ui.count(len(found), where, updated))
        if others:
            st.html(ui.note(f"另有 {sum(map(len, others.values()))} 則刊登疑似是同一間，已合併顯示，可在卡片下方查看。"))
    count, here, items, kept = shown_count(repr((chosen, sort, words))), params(), [], favorites.saved()
    for index, line in found.head(count).iterrows():
        f = store.record(line)
        more = ui.other_posts([(x, ui.link(here, id=x["id"])) for x in others.get(same[index], [])]) if others else ""
        items.append(ui.card(f, rating_of(f, bundle), ui.link(here, id=f["id"]), f["id"] in kept, by_total, bool(chosen["mates"]), more, budget, f["id"] in kept and kept[f["id"]]["compared"], ui.danger(f)))
    st.html(ui.homes(items))
    if by_total:
        st.caption("每月總支出含租金、管理費、水電、瓦斯和網路。標示「起」的房源有費用未列出。開價已扣除補助的房源無法估算，設定總支出上限時不會顯示。")
    if len(found) > count and count < 240 and st.button("瀏覽更多房源", key="more"):
        st.query_params["n"] = str(count + PAGE)
        st.rerun()
    recent_homes()
    compare_tray(everything, kept, here)
    st.html(ui.footer(updated))


def with_total(df):
    """找房健檢有設總支出上限時，間數要和搜尋頁同一個基準。"""
    return with_own_costs(df, cost_settings()) if uses_total() else df


def relaxing(df):
    """找房健檢兩頁共用：目前的條件、每一項有多重要、疑似同一間的分組。"""
    words, now = typed(), (store.version(APP_DB), tuple(alive.gone().items()))
    mask = df.index.isin(with_words(now[0], tuple(picked("to") or ()), now[1], words, df).index) if words else None
    found = relax.conditions(df, params(), mask)
    return found, relax.importance(found, (st.query_params.get("pick") or "")), same_homes(*now, df)


def fix_page(df, bundle, updated):
    """找房健檢第一步：哪些條件不能改。"""
    df = with_total(df)
    found, marks, same = relaxing(df)
    here = params()
    st.html(ui.health_top("哪些條件對你最重要？", ui.link(here, page=None, pick=None)) + (cost_basis(cost_settings()) if uses_total() else ""))
    if not found:
        st.html('<p>你還沒有設定搜尋條件。請先回到搜尋結果，選擇地區、租金或設備。</p>')
        return st.html(ui.footer(updated))
    say = st.empty()
    with st.container(key="conds"):
        for i, c in enumerate(found):
            with st.container(key=f"cond_{i}"):
                st.html(f'<p class="cond"><span>{ui.e(c.name)}</span><b>{ui.e(c.levels[0].text)}</b></p>')
                marks[i] = st.segmented_control(f"{c.name}：{c.levels[0].text}", list(relax.IMPORTANCE), default=marks[i], format_func=relax.IMPORTANCE.get, key=f"mark_{c.key}", required=True, label_visibility="collapsed", width="stretch")
    most = relax.alone(df, found, marks, same)
    say.html("<p>" + ("所有條件都設為「必要」，目前沒有可調整的項目。" if all(m == relax.LOCK for m in marks) else f"只放寬其中一項，最多有 {most:,} 間。" + ("可能需要同時調整幾項。" if most < relax.ENOUGH else "")) + "<br>必要條件不會調整；「優先保留」會盡量維持；「可放寬」會優先嘗試調整。</p>")
    st.html(f'<p class="go"><a class="btn main" href="{ui.e(ui.link(here, page="plans", pick="".join(map(str, marks))))}">查看建議方案</a></p>' + ui.footer(updated))


def plans_page(df, bundle, updated):
    """找房健檢第二步：比較幾種改法。每一種都連到套用自己條件的搜尋結果。"""
    df = with_total(df)
    found, marks, same = relaxing(df)
    basis = cost_basis(cost_settings()) if uses_total() else ""
    here, was = params(), relax.pack(params())
    again, back = ui.link(here, page="fix"), ui.link(here, page=None, pick=None)
    plans, now = relax.plans(df, found, marks, same) if found else ([], 0)
    if plans:
        st.html(ui.health_top(f"有 {len(plans)} 種調整方式" if len(plans) > 1 else "這樣調整，可以增加選擇", back) + basis
                + ui.plans(plans, found, marks, now, [ui.link(relax.applied(here, found, x.combo), was=was) for x in plans], again))
    else:
        loose = [(found[j], n, ui.link(here, pick="".join(str(relax.FREE if i == j else m) for i, m in enumerate(marks)))) for j, n in relax.unlock(df, found, marks, same) if n > now]
        st.html(ui.health_top(f"保留所有必要條件時，最多找到 {now:,} 間", back) + basis + ui.locks(loose, now, again))
    st.html(ui.footer(updated))


def chart(figure, key, **more):
    return st.plotly_chart(figure, theme=None, config=market.CONFIG, key=key, **more)


def rent_budget():
    """搜尋時設定過的月租上限，行情頁直接沿用。每月住房總預算含水電等費用，不能當成月租。"""
    try:
        high = int(float(st.query_params.get_all("rent")[1]))
    except (IndexError, ValueError, OverflowError):
        return None
    return max(3000, high) // 500 * 500 if 0 < high < store.RENT_MAX else None


def pick_area(key):
    """點了圖上的行政區，就換成看那一區的路段。"""
    points = st.session_state[key].selection.points
    if points:
        change_areas([points[0]["y"]])


def change_areas(names):
    """行政區會影響整頁，不只這一段，所以要請整頁重畫。"""
    st.session_state["areas"], st.session_state["whole_page"] = names, True


@st.fragment
def area_section(whole, found, chosen, kind):
    """沒選地區時比各區，選了就比裡面的路段。換單位時只重畫這一段。"""
    if st.session_state.pop("whole_page", False):
        st.rerun()
    place = "、".join(chosen)
    with section("area", f"{place}各路段的刊登租金" if chosen else "各行政區的刊登租金", ""):
        say = st.container()
        by = st.segmented_control("看", ["每月租金", "每坪租金"], default="每月租金", key="by", required=True, label_visibility="collapsed")
        per, unit = by == "每坪租金", "元／坪" if by == "每坪租金" else "元"
        full = market.roads_table(found, per) if chosen else market.districts_table(whole, per)
        every = not chosen and st.session_state.get("every_area", False)
        table = full if every else market.busiest(full)
        if len(table) >= 2:
            low, high = table.iloc[0], table.iloc[-1]
            among = f"刊登數最多的 {market.FEW} {'個路段' if chosen else '區'}裡，" if len(full) > len(table) else ""
            say.html(ui.lead(f"{among}{low['district']}的中位數最低，{low['middle']:,.0f} {unit}；{high['district']}最高，{high['middle']:,.0f} {unit}。"))
            if not per:
                st.html(ui.BOX_KEY)
            key = "road_chart" if chosen else "area_chart_all" if every else "area_chart"          # 展開和收起各用一張圖，才不會留下舊的字
            more = {} if chosen else {"on_select": lambda: pick_area(key), "selection_mode": "points"}
            chart(market.area_chart(table, unit), key, **more)
        else:
            say.html(ui.lead("各路段的資料不足，無法比較。" if chosen else "這個範圍的資料不足，請增加行政區或更換房型。"))
        if chosen:
            st.button("回到各區比較", key="all_areas", type="tertiary", on_click=change_areas, args=([],))
        elif len(full) > market.FEW:
            st.button(f"只看刊登數最多的 {market.FEW} 區" if every else f"查看全部 {len(full)} 區", key="more_areas", type="tertiary", on_click=st.session_state.update, args=({"every_area": not every},))
        dear = 0 if per or len(table) < 2 else market.too_dear(table)
        st.caption(f"少於 {rent_map.ENOUGH} 間的不顯示。{'各路段的刊登數較少，數字僅供參考。' if chosen else '點選行政區，可以查看各路段。'}{f'另有 {dear} 間開價較高，超出圖表範圍。' if dear else ''}")
        if len(table) >= 2:
            with st.expander("查看詳細數字"):
                st.html(ui.plain_table(["路段" if chosen else "行政區", f"中位數（{unit}）", "中間 50% 的開價", "刊登數"], [[x.district, f"{x.middle:,.0f}", f"{x.low:,.0f}～{x.high:,.0f}", f"{x.total:,}"] for x in table.itertuples()]))


@st.fragment
def why_section(df, found, kind, bundle):
    """坪數、捷運、樓層，一次看一個。切換時只重畫這一段。"""
    name = lambda t: ui.title_of({"title": t, "kind": kind})[:24]
    with section("why", "租金和哪些條件有關？", ""):
        look = st.segmented_control("看", ["坪數", "離捷運多遠", "樓層和電梯"], default="坪數", key="why", required=True, label_visibility="collapsed")
        if look == "樓層和電梯":
            table = market.floor_table(found)
            st.html(ui.lead(market.floor_words(found)))
            if len(table) >= 2:
                chart(market.floor_chart(table), "floor_chart")
            return st.caption("圖上的點代表各組的月租中位數。各組房源的屋齡和坪數也可能不同，差距不能全歸因於電梯。頂樓加蓋請另外確認是否合法，以及能否申請租補。")
        if look == "坪數":
            here, trend = market.size_trend(found)
            words, figure, left = market.size_words(trend), market.size_chart(here, trend, name), "最大和最貴的 2%"
        else:
            here, table = market.walk_dots(found), market.walk_table(found)
            words, figure, left = market.walk_words(table), market.walk_chart(here, table, name), f"走超過 {market.FAR} 分鐘和最貴的 2% "
        st.html(ui.lead(words))
        picked = chart(figure, "size_chart" if look == "坪數" else "walk_chart", on_select="rerun", selection_mode="points")
        ids = [p["customdata"][0] for p in picked.selection.points if p.get("customdata")]
        line = df[df["id"].isin(ids[:1])]
        if len(line):
            f = store.record(line.iloc[0])
            with st.container(key="picked"):
                st.html(ui.pick(f, rating_of(f, bundle), ui.link(params(), id=f["id"]), f["id"] in favorites.saved()))
        st.caption(f"每個點是一間房源，點選可以查看。{f'圖上隨機抽樣顯示 {market.DOTS} 間，統計使用全部房源。' if len(here) > market.DOTS else ''}{left.strip()} 未顯示在圖上。{'橫線是每一段的月租中位數。' if look != '坪數' else ''}")


def market_page(df, bundle, updated):
    bound = {"bind": "query-params"}
    top = st.container()
    with st.container(key="market_box"):
        a, b, c, d = st.columns([1.55, 1.05, 1.2, 1.2], gap="medium")
        kind = a.segmented_control("房型", store.KINDS, default=rent_map.DEFAULT_KIND, key="look", required=True, **bound)
        city = b.segmented_control("縣市", ["雙北", *store.CITIES], default="雙北", key="where", required=True, **bound)
        city = None if city == "雙北" else city
        areas = sorted((df if not city else df[df["city"] == city])["district"].unique())
        chosen = c.multiselect("行政區", areas, key="areas", placeholder=ANY, **bound)
        big = kind == "整層住家"
        most = 100_000 if big else 40_000
        budget = d.slider("月租上限（元）", 3000, most, min(most, rent_budget() or (30_000 if big else advise.BUDGET)), 500, format="localized", key=f"can_pay_{kind}")
    whole = market.fair(df, kind, city)
    found = market.fair(df, kind, city, chosen)
    place = "、".join(chosen) or city or "雙北"
    if len(found) < 20:
        top.html(f'<h1 class="page">{ui.e(place)}只有 {len(found)} 間{ui.e(kind)}</h1>')
        st.html(ui.note("這個範圍的資料不足，請增加行政區或更換房型。"))
        return st.html(ui.footer(updated))
    s = market.overview(found)
    top.html(f'<h1 class="page">{ui.e(place)}{ui.e(kind)}的刊登月租 <span class="nowrap">{round(s["low"], -2):,.0f}～{round(s["high"], -2):,.0f} 元</span></h1>')
    # 連過去的條件只留地區、房型和預算，並排除行情不算的刊登，間數才會和這裡寫的一樣
    query = ui.link({"to": params().get("to", []), "district": chosen, "rent": [0, min(budget, store.RENT_MAX)], "avoid": market.LEFT_OUT}, kind=kind, city=city)
    see = "查看這些房源" if budget < store.RENT_MAX else "查看不限租金的房源"          # 搜尋的租金拉到最右邊是不限，不能說是同一批
    with st.container(key="part_rent"):
        share = market.affordable(found["rent"], budget)
        st.html(ui.lead(f"月租上限 {budget:,} 元，有 {int((found['rent'] <= budget).sum()):,} 間符合，占 {share * 100:.0f}%。標題列出的是中間 50% 的刊登開價。", f' <a href="{ui.e(query)}">{see}</a>'))
        chart(market.rent_chart(found["rent"], kind, budget), "rent_chart")
        st.html(ui.market_numbers(s))
        with st.expander("更多統計數字"):
            st.html(ui.market_details(s))
    area_section(whole, found, chosen, kind)
    why_section(df, found, kind, bundle)
    rows = market.kinds_table(market.fair(df, None, city, chosen))
    with section("kinds", "各房型的刊登租金", ""), st.container(key="kinds_box"):
        most_of = max(rows, key=lambda r: r["total"])
        st.html(ui.lead(f"{rows[0]['kind']}的中位數最低，{rows[0]['middle']:,.0f} 元；{most_of['kind']}的刊登數最多，占 {most_of['share'] * 100:.0f}%。" if len(rows) > 1 else f"{place}目前只有{rows[0]['kind']}的資料足夠比較。"))
        a, b = st.columns([1, 1.9], gap="large", vertical_alignment="center")
        with a:
            chart(market.kinds_chart(rows, kind), "kinds_chart")
        b.html(ui.kinds(rows, kind))
    moves_section(df, updated)
    index = market.rent_index(APP_DB)
    if len(index) > 4:
        with section("index", "租金這幾年漲了多少？", ""):
            first, last = index.iloc[0], index.iloc[-1]
            change = (last["rent_index"] / first["rent_index"] - 1) * 100
            st.html(ui.lead(f"台北市從 {market.season_name(first['season'])}到 {market.season_name(last['season'])}，租金{'漲' if change >= 0 else '跌'}了 {abs(change):.0f}%。"))
            chart(market.index_chart(index), "index_chart")
            st.caption("臺北市政府公布的住宅租金指數，只有台北市，不分房型。資料來源：臺北市政府地政局，臺北市資料大平臺。")
    st.container(key="market_note").caption("除了租金指數，本頁數字都依虛構的示範房源計算，不代表實際行情。" if paths.FAKE else "本頁依 591 目前的刊登開價計算，不含已確認的社會住宅和開價已扣除補助的房源，重複刊登已排除。實際成交價可能不同。")
    st.html(ui.footer(updated))


def cost_inputs(homes):
    """試算用的假設。綁在網址上，看別間時會沿用。"""
    bound = {"bind": "query-params"}
    a, b, c, d = st.columns(4, gap="medium")
    normal = a.slider("平常每月用電（度）", 0, 500, costs.NORMAL, 10, key="kwh", help="以一人估算，較少開冷氣時，每月約用 50～120 度電。", **bound)
    summer = b.slider("夏天每月用電（度）", 0, 800, costs.SUMMER, 10, key="hot", help="以一人估算，每天開冷氣時，每月約用 200～370 度電。", **bound)
    tap = c.slider("每月用水（度）", 0, 30, costs.TAP, 1, key="tap", help="以一人估算，每月約用 5～8 度水。刊登載明固定水費的房源，不受這項設定影響。", **bound)
    people = 1
    if any(f["kind"] == "整層住家" for f in homes):
        people = d.number_input("整層合租人數", 1, 10, 1, key="share", help="僅適用於整層住家。租金、押金及其他費用會依人數平均分攤。", **bound)
    a, b, c, d = st.columns(4, gap="medium")
    days = a.number_input("每週通勤幾天", 0, 7, 0, 1, key="days", help="填寫天數後，才會把交通費計入總支出。", **bound)
    fare = b.number_input("每天交通費（元）", 0, 2000, costs.FARE, 5, key="fare", help="來回合計。有買月票的話，把月票除以每月通勤天數。", **bound)
    wash = c.number_input("每月自助洗衣幾次", 0, 60, 0, 1, key="wash", help=f"每次以 {costs.WASH} 元估算。房間裡有洗衣機就填 0。", **bound)
    extra = d.number_input("其他費用（元／月）", 0, 50_000, 0, 100, key="extra", help="例如停車費，會一併計入總支出。", **bound)
    return dict(normal=normal, summer=summer, people=int(people), tap=int(tap), days=int(days), fare=int(fare), wash=int(wash), extra=int(extra))


def own_budget():
    """使用者設定過的每月預算；沒設定過是 None，不拿預設值來提醒。"""
    text = (st.query_params.get_all("budget") or [""])[0]
    return quiz.read_budget(text) if text.replace(".", "", 1).isdecimal() else total_limit()


def cost_section(f):
    answer = st.container()
    with st.expander("改成我的用量：水電、通勤、洗衣"), st.container(key="cost_inputs"):
        settings = cost_inputs([f])
    if study := research():
        study.tried(f, settings)
    month = costs.monthly(f, **settings)
    answer.html(ui.cost_box(f, month, costs.move_in(f, month["people"]), own_budget()))


def cost_settings(f=None):
    """試算用的假設目前是多少。適合度排在輸入框上面，要先知道。沒給 f 是整批計算用的，合租人數由計算時再看房型。"""
    def now(key, usual, most):
        try:
            return min(most, max(0, int(float((picked_value(key) or [usual])[0]))))
        except (TypeError, ValueError, OverflowError):
            return usual
    days = now("days", 0, 7)          # 沒有通勤時，交通費改了也不影響總支出
    return dict(normal=now("kwh", costs.NORMAL, 500), summer=now("hot", costs.SUMMER, 800), extra=now("extra", 0, 50_000), tap=now("tap", costs.TAP, 30), days=days, fare=now("fare", costs.FARE, 2000) if days else costs.FARE, wash=now("wash", 0, 60), people=max(1, now("share", 1, 10)) if f is None or f["kind"] == "整層住家" else 1)


def fit_of(f, here):
    """這間的適合度。預算和比重跟著上一頁：從比較頁來就用那邊的設定，其他用個人推薦的，沒設定過用預設。

    費用一律用這一頁的試算設定，才會和價格卡片上的每月總支出一致。
    """
    settings = cost_settings(f)
    first = lambda key: (here.get(key) or [""])[0]
    place, aid = first("to") if first("to") in transit.places() else "", first("aid") == "true"
    budget = quiz.read_budget(first("budget") or total_limit())
    if first("page") == "saved":
        try:
            budget = min(200_000, max(3000, int(float(first("budget")))))
        except (ValueError, OverflowError):
            budget = advise.BUDGET
        level = lambda k, w: min(10, int(x)) if (x := first(f"w_{k}").removesuffix(".0")).isdecimal() and len(x) < 4 else round(w / 5)          # 比較頁自訂的比重
        weights = care_weights(first("care") if first("care") in cares() else cares()[0], {k: level(k, w) for k, w in advise.WEIGHTS.items()})
        x = advise.rank([f], weights, budget, aid, settings)[0]
    else:
        weights = dict(zip(advise.WEIGHTS, quiz.read_weights(first("w")) or advise.WEIGHTS.values()))
        x = advise.rank([f], weights, budget, aid, settings)[0]
    names = quiz.NAMES if place else [*quiz.NAMES[:1], "捷運近", *quiz.NAMES[2:]]
    change = ui.link({k: v for k, v in here.items() if k not in ("id", "page", "care")}, page="match", budget=str(quiz.read_budget(budget)), w=first("w") or "-".join(map(str, advise.WEIGHTS.values())))
    return ui.fit(x, names, weights, transit.short(place).removesuffix("外雙溪校區") if place else "", budget, change, own=settings != costs.USUAL)


def add_to_compare(f):
    if message := favorites.add_to_compare(f["id"], int(f["rent"]), f["title"]):
        st.toast(message)


def keep_buttons(f, here):
    kept = favorites.saved()
    mine, side = f["id"] in kept, [n for n, x in kept.items() if x["compared"]]
    with st.container(key="two"):
        a, b = st.columns(2, gap="small")
        a, b = (box.container(key=f"{name}_{"on" if on else "off"}") for box, name, on in ((a, "heart", mine), (b, "side", f["id"] in side)))
        a.button("已收藏" if mine else "收藏房源", key="keep", width="stretch", help="再按一次就取消收藏" if mine else None, on_click=favorites.toggle, args=(f["id"], int(f["rent"]), f["title"]))
        b.button("已加入比較" if f["id"] in side else "加入比較", key="side_by_side", width="stretch", help="再按一次就移出比較" if f["id"] in side else None, on_click=add_to_compare, args=(f,))
    go = ""             # 沒有要說的也放一個空的，下面的按鈕才不會換位置而閃一下
    if f["id"] in side:
        go = f'比較清單有 {len(side)} 間，<a href="{ui.e(ui.link(here, id=None, page="saved"))}">去比較</a>' if len(side) > 1 else f"已選 1／{favorites.MOST} 間，再加一間就能並排比較"
    st.html(f'<p class="sidenote">{go}</p>')


def search_link(budget, aid):
    """只看每月總支出在預算內的。要先扣租補再比的，由推薦頁處理，因為每一區能領的金額不同。"""
    keep = {k: v for k, v in params().items() if k not in ("page", "id", "n", "rent", "care", "need")}
    if aid:
        return ui.link(keep, page="match")
    return ui.link(keep, total=max(store.TOTAL_MIN, budget // store.TOTAL_STEP * store.TOTAL_STEP) if budget < store.RENT_MAX else None, sort=store.CHEAPEST)


def compare_section(side, bundle, kept, here):
    """並排比較：結論、條件、表格、怎麼選。"""
    top = st.container()
    with st.expander("更改條件"), st.container(key="advice_box"):
        place = st.selectbox("學校或捷運站", list(transit.places()), index=place_index(), key="compare_to", placeholder="輸入校名或站名", on_change=go_to, args=("compare_to",))
        a, b = st.columns([1, 2], gap="medium", vertical_alignment="bottom")
        budget, aid = budget_input(a), aid_input(b)
        mode, custom = care_input()
        settings = cost_inputs(side)
    weights = care_weights(mode, custom)
    ranked = advise.rank(side, weights, budget, aid, settings)
    homes = [x["home"] for x in ranked]
    ratings, months, short = [rating_of(f, bundle) for f in homes], [costs.monthly(f, **settings) for f in homes], board.names(homes)
    groups, silent = compare.table(homes, ratings, [x["warnings"] for x in ranked], settings)
    title, why = board.headline(ranked, short, months)
    with top:
        care = "" if mode == advise.EVEN else "，比重和個人推薦相同" if mode == FOLLOW else f"，{mode}"
        st.html(f'<h1 class="page">{ui.e(title)}</h1><p class="bwhy">{ui.e(why)}</p><p class="bset">以{f"到{transit.short(place)}、" if place else ""}每月住房總預算 {budget:,} 元計算{"，扣掉租補" if aid else ""}{care}</p>')
        if over := advise.all_over(ranked):
            st.html(ui.over_budget(over[1], search_link(budget, aid)))
    st.html(board.table(ranked, short, months, groups, silent, ratings, kept, here))
    with section("advice", "怎麼選", ""):
        spot = st.container()
        said = told(ranked, weights, budget, st.container(key="ask_box"), st.container())
        swaps = advise.switches(side, weights, budget, aid, settings)
        spot.html(board.note(ranked, short, months, said, [(advise.plain_reason(x), advise.plain_watch(x)) for x in ranked], swaps))
        how_scored(ranked, weights, extra=True)
    return weights, budget, aid, settings


def place_index():
    place = (picked("to") or [ANY])[0]
    return list(transit.places()).index(place) if place in transit.places() else None


FOLLOW = "和個人推薦相同"


def own_share():
    """在個人推薦拉過的比重；沒拉過或和預設一樣是 None。"""
    values = quiz.read_weights((picked("w") or [""])[0])
    return dict(zip(advise.WEIGHTS, values)) if values and values != list(advise.WEIGHTS.values()) else None


def cares():
    """比較時可以選的重點，第一個是預設。在個人推薦拉過比重就先沿用，兩頁的適合度才會相同。"""
    return [FOLLOW] * bool(own_share()) + list(advise.MODES)


def care_weights(mode, custom=None):
    return advise.weights_for(advise.CUSTOM, own_share()) if mode == FOLLOW else advise.weights_for(mode, custom)


def care_input():
    mode = st.segmented_control("找房時，你最在意什麼？", cares(), default=cares()[0], key="care", required=True, bind="query-params")
    custom = None
    if mode == advise.CUSTOM:
        custom = {k: c.slider(k, 0, 10, round(w / 5), key=f"w_{k}", bind="query-params") for c, (k, w) in zip(st.columns(5, gap="medium"), advise.WEIGHTS.items())}
        if not any(custom.values()):
            st.caption("各項比重皆為 0，目前採用預設比重。")
    return mode, custom


def told(ranked, weights, budget, ask, hint):
    """AI 寫的推薦理由。按了按鈕才會把條件傳出去，沒有就回傳 None。"""
    asked = st.session_state.pop("ask_advice", False)
    args = (ranked, weights, budget)
    # 沒按按鈕時只讀存檔，不會把內容傳出去
    said, message = advise.explain(*args, key="cached", call=cached_only)
    if asked and not said:
        with st.spinner("AI 正在整理推薦理由，約需 5～20 秒"):
            said, message = advise.explain(*args)
        if not said:
            st.warning(f"{message}目前無法產生 AI 說明，你仍可查看系統整理的理由和評分明細。")
    if said and message:
        st.caption(message)
    if ai_closed():
        hint.caption("示範版未開放 AI 推薦理由，目前的理由由系統依評分整理。")
    elif said:
        hint.caption("上面是 AI 整理的推薦理由。條件改變後，可以再產生一次。")
    else:
        ask.button("請 AI 說明推薦理由", key="ask", type="primary", on_click=lambda: st.session_state.update(ask_advice=True))
        hint.caption(advise.PRIVACY_NOTE + (f"每次提供前 {advise.MOST} 名的推薦理由。" if len(ranked) > advise.MOST else ""))
    return said


def how_scored(ranked, weights, extra=False):
    """分數表和給分方式。extra：上面的雷達圖多畫了兩項，要說明不計分。"""
    labels = [advise.named(k, ranked) for k in weights]
    with st.expander("分數怎麼算"):
        if extra:
            st.caption("適合度用下表五項計算。雷達圖多畫的兩項只供參考，不計入適合度：居住條件看可否開伙、養寵物、有無性別限制和對外窗；價格合理看開價和預估範圍的關係。")
        st.html(ui.score_table(ranked, weights, labels))
        near = "通勤時間在 15 分鐘內得 100 分，60 分鐘以上得 0 分。" if "通勤" in labels else "步行至捷運站在 5 分鐘內得 100 分，20 分鐘以上得 0 分。"
        st.caption("分數用來比較這批房源，不代表你會喜歡的機率。各項滿分 100 分，依你設定的比重加權後加總。預算方面，每月支出不超過預算的一半得 100 分，剛好用完預算得 60 分，超出預算三成得 0 分。"
                   f"超出預算三成以上的房源不列為優先推薦，一律排在其他房源之後。{near}每人空間達 12 坪得 100 分，2 坪以下得 0 分。"
                   "設備依冷氣、冰箱、洗衣機、床、衣櫃、陽台、電梯及對外窗的項目數計分。安心分數依避雷分析結果扣分。")


@st.cache_resource(max_entries=60, show_spinner=False)
def quiz_data(changed, place, budget, only, aid, homes, settings, _df, _bands):
    return quiz.prepare(with_own_costs(_df, dict(settings)), _bands, place, budget, only, aid, homes)


def match_page(df, bundle, updated):
    """全站推薦：選學校、預算，再拉比重。選擇都寫在網址上，看完詳細頁回來還在。"""
    here = params()
    first = lambda key: (here.get(key) or [""])[0]
    place = first("to") if first("to") in transit.places() else ""
    budget, weights, aid = quiz.read_budget(first("budget")), quiz.read_weights(first("w")), first("aid") == "true"
    only = [x for x in quiz.CHOICES if x in here.get("kind", []) or quiz.NEEDS.get(x) in here.get("want", [])]

    def done():
        sent = st.session_state["quiz"].get("act")
        if not sent:
            return
        x = quiz.clean(sent)
        others = [w for w in here.get("want", []) if w not in quiz.NEEDS.values()]
        now = {"to": x["place"], "budget": str(x["budget"]), "w": "-".join(map(str, x["weights"])) if x["weights"] else "", "set": "-".join(map(str, x["set"])),
               "kind": [k for k in x["only"] if k not in quiz.NEEDS], "want": others + [quiz.NEEDS[k] for k in x["only"] if k in quiz.NEEDS]}
        for key, value in now.items():
            if value:
                st.query_params[key] = value
            else:
                st.query_params.pop(key, None)

    settings, df = cost_settings(), df[~df["unconfirmed"]]          # 待確認的不主動推薦
    data, scores = quiz_data((store.version(APP_DB), len(df)), place, budget, tuple(only), aid, weights is not None, tuple(settings.items()), df, bundle["bands"])
    if weights is None:
        st.html(ui.explore_invite())
    quiz.show({**data, "start": 3 if weights else 1, "place": place, "short": transit.short(place).removesuffix("外雙溪校區"), "budget": budget, "weights": weights or list(advise.WEIGHTS.values()), "set": quiz.read_set(first("set")) if weights else [],
               "only": only, "aid": aid, "own": costs.told(settings), "usual": ui.link({k: v for k, v in here.items() if k not in costs.KEYS}), "saved": list(favorites.saved()), "query": ui.link({k: v for k, v in here.items() if k not in ("id", "w", "set", "n")})[1:]}, done)
    if scores is not None:
        words_section(df, scores, weights, budget, aid, settings)
        st.caption(f"已確認的社會住宅、開價已扣除補助、開價明顯偏低，地圖位置可能標錯，沒有照片，以及最近一次核對時沒看到的房源不列入推薦。可能是社會住宅的會保留並標示。{'通勤時間為估算值，實際時間請以地圖為準。' if place else ''}")
    st.html(ui.footer(updated))


def words_section(df, scores, weights, budget, aid, settings):
    """前幾名的推薦理由和雷達圖。排名用畫面上那一份，不重算。"""
    best = recommend.ranked(scores, weights, advise.MOST)
    total = dict(zip(best["id"], best["total"]))
    share = dict(zip(advise.WEIGHTS, weights))
    top = advise.rank([store.record(df.loc[i]) for i in best.index], share, budget, aid, settings)
    for x in top:
        x["total"] = int(total[x["home"]["id"]])
    top.sort(key=lambda x: list(total).index(x["home"]["id"]))
    with section("words", f"前 {len(top)} 名的推薦理由", ""):
        spot = st.container()
        with st.container(key="ai_box"):
            said = told(top, share, budget, st.container(key="ask_box"), st.container())
        spot.html(ui.said_box(top, said, params(), [(advise.plain_reason(x), advise.plain_watch(x)) for x in top], {k: advise.named(k, top) for k in share}))
        how_scored(top, share)


SAMPLE = """近捷運溫馨小套房，走路 5 分鐘到站，生活機能超方便！
租金 9,500 元，押金三個月，水費 200 元，電費一度 6.5 元，冷氣另計。
房間在五樓，爬樓梯當運動，空氣好視野佳。
採光自然，窗戶面走道，冬暖夏涼。
限正職上班族，不可開伙、不可養寵物，恕不提供租補及報稅。
喜歡的話可以先匯款付訂再安排看房，手慢無！"""
UNSET = "不確定"


def check_page(df, bundle, updated):
    """AI 避雷助手：貼上任何平台的租屋描述。內容只留在這次瀏覽，不寫進網址。"""
    st.html(f'<h1 class="page">{"房源描述檢查" if ai_closed() else "AI 避雷助手"}</h1>' + ui.note("貼上刊登文字，整理額外費用、承租限制和看房前可以先問的問題。"))
    with st.container(key="check_box"):
        text = st.text_area("房源描述", key="paste", height=220, max_chars=risk_ai.MAX_CHARS, placeholder="貼上完整的刊登文字，例如租金、押金、水電費、設備和入住規定。這裡不會開啟連結。")
        a, b, c = st.columns(3, gap="medium")
        rent = a.number_input("每月租金（選填）", 0, 300_000, 0, 500, key="paste_rent", help="填寫後會估算每月總支出。")
        kind = b.selectbox("房型（選填）", [UNSET, *store.KINDS], key="paste_kind")
        areas = df.groupby("city")["district"].unique()
        area = c.selectbox("行政區（選填）", [UNSET, *(f"{city}{x}" for city in store.CITIES if city in areas for x in sorted(areas[city]))], key="paste_area", help="填寫租金、房型和行政區後，會和同區的刊登租金比較。")
        with st.container(key="check_buttons", horizontal=True):
            go = st.button("重新分析" if st.session_state.get("checked") else "開始分析", key="check_go", type="primary")
            st.button("填入範例", key="check_sample", on_click=lambda: st.session_state.update(paste=SAMPLE, paste_rent=9500, paste_kind="獨立套房"))
        st.caption("請先移除姓名、電話等個人資訊。示範版未開放 AI 分析，貼上的內容由系統規則檢查。" if ai_closed() else
                   "請先移除姓名、電話等個人資訊。點選「開始分析」後，描述會傳送至 Google Gemini，電話、LINE 和 Email 會先遮蔽。免費版可能將內容用於改善產品。網站不會保存你貼上的原文。")
    given = (text.strip(), rent, kind, area)
    if go:
        st.session_state["checked"] = None
        if len(text.strip()) < 15:
            st.warning("請先貼上刊登的文字內容，至少 15 個字。")
        elif not risk_ai.has_words(text):
            st.warning("這裡不會開啟連結。請複製刊登的文字內容，至少 15 個字。")
        else:
            fields = {} if kind == UNSET else {"kind": kind}
            with st.spinner("正在分析房源描述，約需 5～20 秒"):
                report, message = risk_ai.analyze(text, "", fields)
            visitor.log("risk")
            st.session_state["checked"] = given, report, "" if ai_closed() else message
    if not st.session_state.get("checked"):
        return st.html(ui.footer(updated))
    (text, rent, kind, area), report, message = st.session_state["checked"]
    if given != st.session_state["checked"][0]:
        st.caption("內容已修改，以下是上次的結果。點選「重新分析」即可更新。")
    if message:
        st.warning(message)
    with section("found", "分析結果", "每一項都附上原文，方便你自行核對。" + ("" if report.engine == "規則分析" else "標示「AI 判讀」的項目由 AI 補充，引用的句子已確認出現在原文中。")):
        st.html(ui.urgent(report) + f'<p class="lead">{ui.e(report.summary)}</p>' + ui.findings(report) + ui.side_lists(report) + ui.tips(report))
    if rent:
        month = costs.monthly(costs.pasted(text, rent, None if kind == UNSET else kind))
        with section("spend", "每月大概要花多少錢？", "依你填寫的租金和描述中的費用估算，未提及的項目以一人的平均用量計算。"):
            st.html(ui.cost_brief(month))
            if kind != UNSET and area != UNSET:
                same = market.fair(df, kind, area[:3], [area[3:]])["rent"]
                st.html(ui.against_market(rent, f"{area[3:]}{kind}", market.summary(same) if len(same) >= rent_map.ENOUGH else None))
    st.html(ui.footer(updated))


def saved_page(df, bundle, updated):
    if not favorites.ready():
        return st.html('<p class="quiet">正在讀取你的收藏</p>')
    kept, here = favorites.saved(), params()
    lines = {x["id"]: store.record(x) for _, x in df[df["id"].isin(kept)].iterrows()}
    homes = [lines[n] for n in kept if n in lines]
    side = [f for f in homes if kept[f["id"]]["compared"]]
    if len(side) < 2:
        st.html(f'<h1 class="page">我的收藏{f"（{len(kept)}）" if kept else ""}</h1>')
    if not kept:
        st.html('<p class="quiet">目前還沒有收藏的房源。在房源卡片點愛心，即可收藏並在這裡查看。<a href="?">去找房</a></p>')
    lost, told = [(n, x) for n, x in kept.items() if n not in lines], store.history(APP_DB, kept)
    st.html(ui.news(changes(kept, lines, told, here)) or "<span hidden></span>")
    if len(side) >= 2:
        weights, budget, aid, settings = compare_section(side, bundle, kept, here)
        fit = {x["home"]["id"]: x["total"] for x in advise.rank(homes, weights, budget, aid, settings)}
    else:
        fit, settings = {}, cost_settings()
        if homes:
            st.html(ui.note(f"已選 {len(side)}／{favorites.MOST} 間。選取 2～{favorites.MOST} 間房源，即可並排比較租金、每月總支出、租補和室友資訊。"))
    if settings != costs.USUAL:          # 改過費用設定，卡片上的總支出要和旁邊的適合度同一個基準
        for f in homes:
            month = costs.monthly(f, **settings)
            f.update(people=month["people"], monthly=None if f["monthly"] is None else round(month["average"], -1), monthly_silent="、".join(month["silent"]))
    if homes:
        with section("saved", f"可查看房源（{len(homes)}）", "依適合度排列。" if fit else "依收藏時間由新到舊排列。"):
            shown = sorted(homes, key=lambda f: list(fit).index(f["id"])) if fit else homes
            extra = lambda f: ui.changed(f, kept[f["id"]]) + (f'<p class="fit-line">適合度 <b>{fit[f["id"]]}</b></p>' if fit else "") + ui.compare_button(f, f in side)
            st.html(ui.rows([ui.row(f, rating_of(f, bundle), compare.warnings_of(f), ui.link(here, id=f["id"]), True, extra(f)) for f in shown]))
    if lost:
        with section("lost", f"暫時無法查看（{len(lost)}）", "這些房源可能已下架，或未收錄在本次更新中，之後仍可能重新出現。這裡保留你收藏時的標題和租金。"):
            st.html(ui.gone(lost, alike(lost)))
            st.button(f"移除 {len(lost)} 筆無法查看的收藏", key="clear_lost", help="只從收藏清單移除", on_click=favorites.remove, args=([n for n, _ in lost],))
    recent_homes(most=10)
    move_favorites(len(kept))
    st.html(ui.footer(updated))


def changes(kept, lines, told, here):
    """收藏之後發生的事：漲跌、重新上架、條件改了、下架。"""
    out = []
    for n, x in kept.items():
        since, f = x["saved_at"].replace("T", " ")[:19], lines.get(n)
        title, href = ui.title_of(f) if f else risk.mask(x["title"] or str(n)), ui.link(here, id=n) if f else ""
        if not f:
            out.append((title, href, "暫時無法查看，可能已下架"))
            continue
        later = [e for e in told.get(n, []) if e["at"] > since]
        gap = f["rent"] - x["rent"] if x["rent"] else 0
        what = [f"收藏後{'漲' if gap > 0 else '降'}了 {abs(gap):,.0f} 元"] * bool(gap) + ["重新上架"] * any(e["event"] == "back" for e in later)
        what += [ui.happened(e) for e in later if e["event"] == "terms"][-1:] + ["最近一次核對時沒有看到，請先確認"] * (store.state(f) == store.UNCONFIRMED)
        if what:
            out.append((title, href, "，".join(what)))
    return out


def alike(lost):
    """下架的收藏改找條件接近的：租金上下 15%，知道行政區和房型的話一起帶。"""
    about = store.past(APP_DB, [n for n, _ in lost])
    near = lambda rent: [int(rent * .85) // 500 * 500, min(store.RENT_MAX, -(-int(rent * 1.15) // 500) * 500)]
    return {n: ui.link({"rent": near(x["rent"]) if x["rent"] else [], "district": [about[n]["district"]] if n in about else []}, kind=about[n]["kind"] if n in about else None)
            for n, x in lost if (x["rent"] and x["rent"] < store.RENT_MAX) or n in about}


def moves_section(df, updated):
    """租屋行情最下面的市場動態。"""
    table = pulse.read(APP_DB)
    if table is None or paths.FAKE:
        return
    today, clock = updated[:10].replace("/", "-"), updated[11:]
    with section("moves", "最近的刊登有什麼變化？", "雙北全部房型一起計算，不受上方條件影響。"):
        st.html(pulse.figures(table, today, clock, len(df)))
        st.html('<h3 class="place">每天新刊登幾間</h3>')
        chart(pulse.days_chart(table, today), "days_chart")
        a, b = st.columns(2, gap="large")
        top, cuts = pulse.areas(table, today), pulse.cut_share(df)
        a.html('<h3 class="place">這一週刊登最多的行政區</h3>')
        with a:
            chart(showcase.bars(top.index, top, [f"{v:,} 間" for v in top], [i == 0 for i in range(len(top))], "刊登"), "new_areas")
        b.html('<h3 class="place">哪個價位最常降價</h3>')
        with b:
            most = max((x[1] for x in cuts), default=0)
            chart(showcase.bars([x[0] for x in cuts], [x[1] for x in cuts], [f"{x[1]:.1f}%" for x in cuts], [x[1] == most for x in cuts], "近期降價"), "cut_chart")
        st.caption(f"降價是最近 {store.CUT_DAYS} 天內降過價的比例，依降價前的租金分組。下架只計入最近 {pulse.FRESH} 天內還看得到、之後消失的刊登，不代表已經出租。")


def move_favorites(total):
    """匯出和匯入收藏，換電腦或換瀏覽器時用。"""
    def take():
        file = st.session_state.get("take_in")
        added = favorites.merge(file.getvalue().decode("utf-8", "ignore")) if file else None
        st.session_state["took"] = "無法讀取這個檔案，請選擇由租得懂匯出的收藏檔。" if added is None else f"已匯入 {added} 間。" if added else "檔案裡的房源都已收藏，沒有新增項目。"

    with st.expander("匯出或匯入收藏"), st.container(key="move_box"):
        a, b = st.columns(2, gap="large")
        a.html(ui.note("可用檔案把收藏帶到其他裝置。"))
        a.download_button(f"匯出 {total} 間收藏", favorites.export, "租得懂收藏.json", "application/json", key="take_out", disabled=not total, on_click="ignore")
        b.html(ui.note("匯入會和目前的收藏合併，不會覆蓋，也不會重複。"))
        with b.form("take_form", clear_on_submit=True, border=False):
            st.file_uploader("收藏檔案", type="json", key="take_in", max_upload_size=1, label_visibility="collapsed")
            st.form_submit_button("匯入收藏", on_click=take)
        if said := st.session_state.pop("took", None):
            b.caption(said)


def about_page(df, bundle, updated):
    st.html(ui.about(updated, len(df), not ai_closed()))
    st.html(ui.footer(updated))


def model_page(df, bundle, updated):
    """資料與模型：給想知道背後怎麼做的人看。從關於頁和頁尾進來。"""
    r = showcase.report()
    if not r:
        st.html('<h1 class="page">我們怎麼估租金</h1><p class="quiet">目前沒有可顯示的模型測試結果。</p>')
        return st.html(ui.footer(updated))
    share, here = showcase.weights(bundle), not paths.FAKE
    parts = [("tests", "模型比較"), *([("dots", "預估和開價")] if here else []), *([("why", "什麼影響租金")] if share is not None else []), *([("areas", "各區和房型")] if here else []),
             ("steps", "資料處理"), ("ways", "路程估算"), ("ai", "AI 檢查")]
    st.html(showcase.top(r, len(df)) + ui.jump(parts))
    if not here:
        st.html(ui.note("模型使用真實的刊登資料訓練，這裡是當時的測試結果。示範版的房源為虛構，因此不顯示預估和開價的比較圖。"))
    with section("tests", "哪一種方法的誤差最小？", "誤差中位數越小，代表預估越接近開價。四種方法使用同一批測試刊登。"):
        chart(showcase.methods_chart(r), "methods_chart")
        st.html(showcase.scores(r) + ui.note(showcase.by_kind(r)))
    if here:
        with section("dots", "預估租金和刊登開價相差多少？", "每個點是一間房源。越靠近斜線，預估越接近開價。每一間都由訓練時沒看過它的模型預估。"):
            chart(showcase.dots_chart(df), "dots_chart")
            st.caption(f"圖上隨機抽樣顯示最多 {showcase.DOTS:,} 間，僅包含 {showcase.MOST:,} 元以下的房源。")
    if share is not None:
        with section("why", "模型主要參考哪些資料？", f"把模型用到的 {len(bundle['columns'])} 個特徵合成 {len(share)} 類。"):
            chart(showcase.weights_chart(share), "weights_chart")
            st.caption("這是模型預估時的參考比重，不代表改變某項條件，租金就會跟著改變。")
    if here:
        areas, homes = showcase.by_area(df), market.fair(df)
        with section("areas", "各區和各房型", showcase.area_words(areas)):
            a, b = st.columns(2, gap="large")
            a.html('<h3 class="place">房源最多的行政區</h3>')
            with a:
                chart(showcase.areas_chart(areas, "total"), "count_chart")
            b.html('<h3 class="place">同樣這幾區的誤差中位數</h3>')
            with b:
                chart(showcase.areas_chart(areas, "error"), "error_chart")
            st.html('<h3 class="place">各房型的租金分布</h3>' + ui.note("色塊是中間 50% 的刊登開價，粗線是中位數。"))
            chart(showcase.kinds_chart(homes), "spread_chart")
    with section("steps", "資料如何處理？", ""):
        st.html(showcase.data_steps(r))
    with section("ways", "路程如何估算？", ""):
        st.html(showcase.way_steps())
    with section("ai", "如何檢查 AI 的內容？", ""):
        st.html(showcase.ai_steps())
    st.caption(f"模型訓練日期：{r['訓練時間']}。房源更新時間請見頁尾。")
    st.html(ui.footer(updated))


def ai_closed():
    """示範版的主機沒有放金鑰時，不顯示 AI 的按鈕。"""
    return paths.DEMO and not risk_ai.api_key()


def cached_only(prompt, key):
    raise risk_ai.AiUnavailable("")


@contextmanager
def section(key, title, text):
    with st.container(key=f"part_{key}"):
        st.html(ui.section(title, text, key))
        yield


@st.dialog("全部照片", width="large")
def album(f):
    st.html(ui.all_photos(f))


def risk_section(f, rating):
    asked = f"ai_{f['id']}"
    args = (f["description"], f["title"], f, rating)
    # 沒按按鈕時只讀存檔，不會把內容傳出去
    report, message = risk_ai.analyze(*args, key="cached", call=cached_only)
    has_ai = report.engine != "規則分析"
    if st.session_state.get(asked) and not has_ai:
        with st.spinner("AI 正在分析房源描述，約需 5～20 秒"):
            report, message = risk_ai.analyze(*args)
        visitor.log("risk", f["id"], f["rent"])
        has_ai = report.engine != "規則分析"
        st.session_state[asked] = False
        if not has_ai:
            st.warning(message)
    # 規則寫的結論只是把下面的標題再唸一次，有 AI 的才顯示
    st.html(ui.urgent(report) + (f'<p class="lead">{ui.e(report.summary)}</p>' if has_ai else "") + ui.positives(report) + ui.findings(report, ui.repeated(report, f)))
    if ai_closed():
        st.caption("示範版未開放 AI 分析，以上依系統規則整理。")
    elif not has_ai:
        st.button("重新分析房源描述", key=f"ask_{f['id']}", on_click=lambda: st.session_state.update({asked: True}))
        st.caption(risk_ai.PRIVACY_NOTE)
    return report


def checklist_section(f, report):
    groups = checklist.build(f, report)
    with st.expander(f"查看 {sum(len(x['items']) for x in groups)} 項看房檢查重點"), st.container(key="checklist"):
        for start in range(0, len(groups), 2):
            for column, group in zip(st.columns(2, gap="large"), groups[start:start + 2]):
                column.html(f'<h3 class="place">{ui.e(group["place"])}</h3>')
                for x in group["items"]:
                    # 房東寫的字可能混進提醒，當純文字顯示
                    column.checkbox(plain(x["text"]), key=f"check_{f['id']}_{x['key']}", help=x["why"] or None)


def plain(text):
    """讓 Streamlit 的標籤不要把符號當成 Markdown。"""
    return "".join("\\" + c if c in r"\`*_[]{}<>#$~:|" else c for c in text)


def carried(changed_page):
    """換頁時要帶著的條件。找房和行情頁的地點、房型用不同的網址參數，在這裡互相換算。"""
    here = {k: v for k, v in params().items() if k not in ("id", "page", "n", "pick")}
    if changed_page == "market":        # 在行情頁改過的地點和房型，回到找房時也要跟著改
        area, where, look = picked("areas"), (picked("where") or ["雙北"])[0], (picked("look") or [""])[0]
        here["district"], here["city"] = area, [where] if where in store.CITIES else []
        kinds = here.get("kind", [])
        if look and look not in kinds and (kinds or look != rent_map.DEFAULT_KIND):
            here["kind"] = [look]
    if not here.get("budget") and total_limit():
        here["budget"] = [str(total_limit())]
    return {k: v for k, v in here.items() if v}


def page_links():
    page = st.query_params.get("page", "")
    here = carried(page)
    find = {k: v for k, v in here.items() if k not in ("look", "where", "areas")}
    if page == "match" and find.get("budget"):       # 在推薦頁改過預算，找房的總支出上限也用同一個數字
        find["total"] = [str(int(float(find["budget"][0])) // store.TOTAL_STEP * store.TOTAL_STEP)] if find["budget"][0].replace(".", "").isdecimal() else []
    kinds = find.get("kind", [])
    trend = {**find, "areas": find.get("district", []), "where": find.get("city", []), "look": kinds[:1] or here.get("look", [])}
    clean = lambda x: {k: v for k, v in x.items() if v}
    return {"": ui.link(clean(find)), "market": ui.link(clean(trend), page="market"),
            **{k: ui.link(clean(find), page=k) for k in ("match", "check", "saved")}}


# 按鈕上的字就是段落標題，按了才知道跳到哪裡
PARTS = [("price", "開價和預估租金"), ("subsidy", "租補"), ("place", "位置"), ("cost", "每月花費"), ("risk", "要注意的事"), ("facts", "費用和條件"), ("mates", "室友"), ("walk", "看房清單")]
TITLES = dict(PARTS)


def detail_page(df, bundle, number, updated):
    """回傳還要問 591 的動作，由 site() 等整頁都顯示了再做。"""
    here, away = params(), alive.gone()
    st.html(f'<a class="back" href="{ui.e(ui.link(here, id=None))}">{BACK.get((here.get("page") or [""])[0], "回到搜尋結果")}</a>')
    match = df[df["id"] == number] if number is not None else df.iloc[:0]
    if match.empty:
        st.html('<p class="quiet">暫時找不到這間房源，可能已下架。</p>')
        return
    f = store.record(match.iloc[0])
    rating = rating_of(f, bundle)
    status, study = st.empty(), research()
    if study:
        study.opened(f)
    recent_homes(f)
    with st.container(key="photos"):
        st.html(ui.gallery(f))
        total = len(store.photos(f))
        if total > 1 and st.button(f"查看全部 {total} 張照片", key="album"):
            album(f)
    aid, mates = subsidy.notice(f), roommates.read(f)
    shared = f["kind"] in roommates.SHARED or bool(mates["quotes"])
    st.html(ui.summary(f) + ui.jump([x for x in PARTS if shared or x[0] != "mates"]))
    month, found = costs.monthly(f, **cost_settings(f)), risk.analyze(f["description"], f["title"], f).findings
    st.html(ui.digest(f, rating, month, own_budget(), compare.warnings_of(f), any(x.key in ui.URGENT for x in found)))
    left, right = st.container(key="body").columns([1.9, 1], gap="large")
    with right, st.container(key="card"):
        st.html(ui.price_card(f, rating, aid, ui.must_pay(month, costs.move_in(f, month["people"]), own_budget())))
        st.html(fit_of(f, here))
        st.html(ui.points(f))
        keep_buttons(f, here)
        if study:
            study.rating(f)
        source = st.empty()
        if not paths.FAKE:
            source.link_button("前往 591 查看原刊登 ↗", f["url"], key="source", type="primary", width="stretch", on_click=visitor.log, args=("open_591", f["id"], f["rent"]))
        asked = st.empty()
    with left:
        notice = social_housing.notice(f["social_housing"], f["city"])
        if notice:
            st.html(ui.social(notice))
        with section("price", TITLES["price"], ""):
            st.html(ui.ruler(f, rating))
            if rating == predict.LABELS[0]:
                st.caption("這間的開價明顯低於預估範圍。建議確認是否已扣補貼、有額外費用或承租限制。付款前，請先看房並核對出租人身分與房屋權狀。")
            if rating in predict.LABELS:
                st.caption("預估租金依相近房源的刊登資訊推估，不是成交紀錄，也未完整反映實際屋況和裝潢。")
                st.html(ui.reasons(*explain.price_reasons(bundle, f)))
            st.html(ui.history(store.history(APP_DB, [f["id"]]).get(f["id"], []), f["rent"]) or "<span hidden></span>")
        if study:
            study.invite(f)
        with section("subsidy", TITLES["subsidy"], "政府提供的租金補貼，學生符合資格也可以申請。"):
            st.html(ui.subsidy_box(aid))
        with section("place", TITLES["place"], ""):
            place = (here.get("to") or [None])[0]
            if marks := rent_map.around(f, place):
                rent_map.show_home(marks)
                st.caption("地圖顯示刊登提供的大致位置，實際地址請向出租方確認。")
            else:
                st.html(f'<p class="quiet">{location.WRONG if f.get("misplaced") else "缺少可定位的地址"}，暫不顯示地圖。</p>')
        with section("cost", TITLES["cost"], "租金加上水電、網路等支出。"):
            cost_section(f)
        with section("risk", TITLES["risk"], ""):
            report = risk_section(f, rating)
        with section("facts", TITLES["facts"], ""):
            st.html(ui.facts(f, report) + ui.ask_button(f, report))
            with st.expander("查看刊登原文"):
                st.text(risk.mask(f["description"] or "暫無房源描述"))
        if shared:
            with section("mates", TITLES["mates"], ""):
                st.html(ui.mates_box(mates, bills=not costs.written(f)))
        with section("walk", TITLES["walk"], "依這間的條件整理，看房時可以逐項勾選。勾選只代表你已自行檢查。"):
            checklist_section(f, report)
    others = similar.find_similar(f, alive.still_here(df[~df["unconfirmed"]], away))
    if len(others):
        near = [store.record(x) for _, x in others.iterrows()]
        with section("near", "附近的相似房源", similar.compare(f, others)):
            st.html(ui.similar_rows(near, [similar.differences(f, o) for o in near], here))
    st.html(ui.footer(updated))
    if not paths.DEMO:
        asked.caption("正在確認 591 是否仍有這則刊登…")
        return partial(ask_591, int(f["id"]), status, source, asked, len(others) > 0)
    elif not paths.FAKE:
        asked.caption(f"資料更新於 {updated}，之後可能已出租。聯絡前請先點選上方按鈕，確認刊登是否還在。")


def ask_591(number, status, source, asked, near):
    """頁面先顯示，再當場問 591 這間還在不在，不用等。"""
    state, at = alive.check(number)
    if state == alive.GONE:
        status.html(ui.gone_note(near))
        source.button("原刊登已無法開啟", key="source_gone", disabled=True, width="stretch")
        asked.caption(f"{at[11:16]} 確認，已找不到這則刊登。搜尋和推薦不會再顯示這間房源。")
    else:
        asked.caption(f"{at[11:16]} 確認，591 仍有這則刊登。" if state == alive.HERE else "目前無法確認刊登狀態，請點選上方按鈕前往查看。")


def data_time(df):
    """最近一次真的在 591 看到房源的時間。檔案時間不準：爬蟲被擋住時，檔案一樣會重寫。"""
    seen = df["last_seen_at"].dropna().max() if "last_seen_at" in df and not paths.FAKE else None
    try:
        return datetime.strptime(str(seen)[:16], "%Y-%m-%d %H:%M").strftime(ui.TIME)
    except ValueError:
        return datetime.fromtimestamp(APP_DB.stat().st_mtime, ui.TAIPEI).strftime(ui.TIME)


PAGES = {"saved": saved_page, "market": market_page, "match": match_page, "check": check_page, "about": about_page, "model": model_page, "fix": fix_page, "plans": plans_page}


def research():
    """大數據課的研究只放在自己的電腦，公開版回傳 None。"""
    if paths.DEMO:
        return None
    from rentwise import study
    return study


def site():
    st.set_page_config("RentWise 租得懂", page_icon=str(ui.ICON_FILE), layout="wide", initial_sidebar_state="collapsed")
    st.html(ui.styles())
    study = research()
    if study:
        st.html(study.styles())
    st.html(ui.brand())
    if paths.FAKE:
        st.html(ui.demo_note())
    if not APP_DB.exists() or not MODEL_FILE.exists():
        st.error("目前無法載入房源，請稍後再試。")
        return
    changed = store.version(APP_DB)
    df, bundle = listings(changed), model(MODEL_FILE.stat().st_mtime)
    updated = data_time(df)
    everything = with_commute(df, changed)
    df = on_show(changed, tuple(picked("to") or ()), tuple(alive.gone().items()), everything)
    if study:
        study.ask(df)
        if (page := st.query_params.get("page")) in ("see", "try", "rate") and "id" not in st.query_params:
            from rentwise import tour, trial
            if page == "see":
                tour.page(df, everything)
            elif page == "try":
                trial.flow()
            else:
                trial.rate(df, everything)
            return
    card_actions(df)
    later = None
    here, links = None if "id" in st.query_params else st.query_params.get("page", ""), page_links()
    st.html(ui.nav(len(favorites.saved()), "match" if here == "explore" else here, links))
    if here == "explore":
        from rentwise import explore_page
        explore_page.page(df, everything)
        st.html(ui.footer(updated))
    elif "id" in st.query_params:
        text = st.query_params["id"]
        later = detail_page(everything, bundle, int(text) if text.isdecimal() and len(text) < 16 else None, updated)
    elif study and here == "mine":
        study.mine()
    elif here in PAGES:
        PAGES[here](df, bundle, updated)
    else:
        search_page(df, bundle, updated)
    if study:
        study.line()
    if later:           # 591 可能要等好幾秒，研究狀態和入口要先看得到
        later()


def main():
    if paths.DEMO:              # 公開版只有找房，也沒有裝攝影機的套件
        site()
        return
    from rentwise import backstage
    home = st.Page(site, title="找房", default=True)
    st.navigation([home, *backstage.pages(home)], position="hidden").run()


main()
