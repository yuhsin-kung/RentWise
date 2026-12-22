"""RentWise 租得懂。執行：uv run streamlit run app.py"""

from contextlib import contextmanager
from datetime import datetime, timedelta, timezone

import streamlit as st

from rentwise import advise, checklist, compare, costs, explain, favorites, market, paths, predict, recommend, rent_map, risk, risk_ai, roommates, similar, social_housing, store, subsidy, transit, ui
from rentwise.paths import APP_DB, MODEL_FILE, ROOT

PAGE = 12
TAIPEI = timezone(timedelta(hours=8))      # 公開網站的主機在國外，時間要固定用台灣的
ANY = "不限"
BACK = {"saved": "回到收藏", "market": "回到行情", "match": "回到推薦結果"}
WALKS = {ANY: None, "5 分鐘內": 5, "10 分鐘內": 10, "15 分鐘內": 15, "20 分鐘內": 20}
PRICES = [(0, 8000), (8000, 12_000), (12_000, 18_000), (18_000, 30_000)]     # 租金常用價位
PINGS = {ANY: 0, "5 坪以上": 5, "8 坪以上": 8, "10 坪以上": 10, "15 坪以上": 15, "20 坪以上": 20, "30 坪以上": 30}


@st.cache_resource(max_entries=1, show_spinner="正在載入房源")
def listings(changed):
    return store.load(APP_DB)


@st.cache_resource(max_entries=20, show_spinner=False)
def commutes(changed, place, _df):
    return transit.commute(_df, place)


def with_commute(df, changed):
    """有選目的地時，附上每一間的通勤時間。"""
    place = (picked("to") or [ANY])[0]
    if place not in transit.places():
        return df
    return df.assign(**commutes(changed, place, df), commute_to=transit.short(place))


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


def budget_label():
    try:
        return f"{int(float((picked_value('budget') or [advise.BUDGET])[0])):,} 元以內"
    except ValueError:
        return f"{advise.BUDGET:,} 元以內"


def budget_input(box):
    return box.number_input("每月預算（元）", 3000, 200_000, advise.BUDGET, 500, key="budget", help="預算包含水電等費用。若與他人合租整層，請填寫你個人的每月預算。", bind="query-params")


def aid_input(box):
    return box.checkbox("預計申請租補，以扣除補貼後的金額比較", key="aid", help="暫以單身且未滿 40 歲者的最高補貼金額試算，實際金額以審查結果為準。", bind="query-params")


def set_rent(low, high):
    st.session_state["rent"] = (low, high)


def filters(df, by_budget=False):
    """搜尋條件。都綁在網址上，換頁和看完詳細頁回來條件還在。by_budget：推薦頁用，第三格改填每月預算。"""
    bound = {"bind": "query-params"}
    with st.container(key="search"):
        a, b, c, d = st.columns(4)
        where = [x for x in picked("city") if x != ANY]
        with a.popover(short(picked("district"), "區") if picked("district") else (where or [ANY])[0], key="place_box", width="stretch"):
            city = st.segmented_control("縣市", [ANY, *store.CITIES], default=ANY, key="city", required=True, **bound)
            city = None if city == ANY else city
            areas = (df["district"] if city is None else df.loc[df["city"] == city, "district"]).value_counts().index.tolist()
            districts = st.pills("行政區，可以選好幾個", areas, selection_mode="multi", key="district", **bound)
        with b.popover(short(picked("kind"), "種"), key="kind_box", width="stretch"):
            kinds = st.pills("房型，可以選好幾種", store.KINDS, selection_mode="multi", key="kind", **bound)
        bars, rent, total, aid = None, (0, store.RENT_MAX), None, False
        if by_budget:
            with c.popover(budget_label(), key="budget_box", width="stretch"):
                total, aid = budget_input(st), aid_input(st)
        else:
            with c.popover(money_label(), key="rent_box", width="stretch"):
                bars = st.empty()
                rent = st.slider("每月租金", 0, store.RENT_MAX, (0, store.RENT_MAX), store.RENT_STEP, format="localized", key="rent", help="滑到最右側即可取消租金上限", **bound)
                with st.container(key="prices", horizontal=True):
                    for low, high in PRICES:
                        st.button(f"{low:,}～{high:,}" if low else f"{high:,} 以下", key=f"price_{high}", on_click=set_rent, args=(low, high))
                limit = st.slider("每月總支出上限", store.TOTAL_MIN, store.RENT_MAX, store.RENT_MAX, store.TOTAL_STEP, format="localized", key="total",
                                  help="總支出包含租金、管理費、水電、瓦斯和網路，以一人的平均用量估算。滑到最右側即可取消上限。", **bound)
                total = limit if limit < store.RENT_MAX else None
        with d.popover(target_label(), key="target_box", width="stretch"):
            to = st.selectbox("學校或捷運站", [ANY, *transit.places()], key="to", help="輸入學校簡稱、全名或捷運站名即可搜尋。", **bound)
            within = st.selectbox("通勤時間", [ANY, *transit.STEPS], key="within", disabled=to == ANY, **bound)
            st.caption("通勤時間依距離和捷運路線估算，已含等車與轉乘。較遠的路段以公車或 YouBike 的平均速度計算，實際時間請以地圖為準。")
    with st.container(key="quick", horizontal=True, vertical_alignment="center"):
        wants = st.pills("必要條件", list(store.WANTS), selection_mode="multi", key="want", label_visibility="collapsed", **bound)
        extra = [x for k in ("walk", "ping") for x in picked(k) if x != ANY] + [x for k in ("station", "mates", "avoid") for x in picked(k)]
        with st.popover(f"更多條件 {len(extra)}" if extra else "更多條件", key="more_box", on_change="rerun"):
            left, right = st.columns(2)
            walk = left.selectbox("步行至捷運站", list(WALKS), key="walk", **bound)
            ping = right.selectbox("坪數", list(PINGS), key="ping", **bound)
            stations = st.multiselect("捷運站", sorted(df["walk_station"].dropna().unique()), key="station", placeholder=ANY, **bound)
            avoids = st.pills("排除條件", list(store.AVOIDS), selection_mode="multi", key="avoid", **bound)
            mates = st.pills("目前的室友", roommates.GROUPS, selection_mode="multi", key="mates", **bound)
            st.caption("室友資訊僅適用於雅房、分租套房等合住房型。多數房源未提供這項資訊，設定後可選的房源會較少。")
            done = st.empty()
    chosen = dict(city=city, districts=districts, kinds=kinds, rent=rent, stations=stations, walk_minutes=WALKS[walk], min_ping=PINGS[ping],
                  wants=wants, avoids=avoids, mates=mates, total=total, aid=aid, within=transit.STEPS.get(within) if to != ANY else None)
    left = store.counts(df, chosen)
    if bars:
        bars.html(ui.rent_bars(*store.rent_bars(df, chosen), rent))
    done.button(f"看 {int(store.match(df, **chosen).sum()):,} 間", key="more_done", type="primary", width="stretch", on_click=lambda: st.session_state.update(more_box=False))
    in_order = lambda group, names: [left[group].get(x, 0) for x in names]
    st.html(ui.tallies({"want": in_order("wants", store.WANTS), "avoid": in_order("avoids", store.AVOIDS), "kind": in_order("kinds", store.KINDS),
                        "district": in_order("districts", areas), "mates": in_order("mates", roommates.GROUPS)}))
    hidden = [("city", city, city)] * bool(city) + [("district", x, x) for x in districts] + [("kind", x, x) for x in kinds]
    hidden += [("rent", None, rent_label())] * (rent != (0, store.RENT_MAX))
    hidden += [("total", None, f"每月總支出 {total or 0:,} 元以下")] * (total is not None and not by_budget)
    hidden += [("to", None, f"到{transit.short(to)}{'' if within == ANY else ' ' + within}")] * (to != ANY)
    hidden += [("mates", x, f"室友{x}") for x in mates] + [("station", x, f"{x}站") for x in stations] + [("avoid", x, f"排除{x}") for x in avoids]
    hidden += [("walk", walk, f"步行至捷運站 {walk}")] * (walk != ANY) + [("ping", ping, ping)] * (ping != ANY)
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
def map_section(df, found, chosen, bundle, total):
    """只有這一塊會在點地圖時重跑，搜尋條件不動。"""
    kinds = chosen["kinds"] or store.KINDS
    if len(kinds) > 1:
        # 行情只能同房型相比，所以一次看一種
        start = rent_map.DEFAULT_KIND if rent_map.DEFAULT_KIND in kinds else kinds[0]
        kind = st.segmented_control("選擇房型", kinds, default=start, key="look", required=True, bind="query-params")
    else:
        kind = kinds[0]
    here = found[found["kind"] == kind]
    total.html(ui.count(len(here), kind))
    stats = rent_map.district_stats(df, kind)
    left, right = st.columns([2.2, 1], gap="medium")
    with left:
        picked = rent_map.show(rent_map.payload(here, stats, chosen["districts"]), key="map")
        st.html(ui.map_legend(rent_map.legend(stats)))
        st.caption(rent_map.explain(kind, int(here["lat"].isna().sum())))
    kept = favorites.saved()
    with right.container(key="side", height=580, border=False):
        lines = here[here["id"].isin(picked[:rent_map.MOST])].sort_values("rent")
        if len(lines):
            near = [store.record(x) for _, x in lines.iterrows()]
            st.html(ui.picks([ui.pick(f, rating_of(f, bundle), ui.link(params(), id=f["id"]), f["id"] in kept) for f in near], len(near)))
        else:
            st.html(ui.ranking(stats, kind, params()))


def sorts():
    """可以用的排序。沒選目的地就沒有通勤時間可排。"""
    return [x for x in store.SORTS if x != store.CLOSEST or target_label() != ANY]


def search_page(df, bundle, updated, links):
    on_map = st.query_params.get("view") == MAP
    if not on_map:
        st.html(ui.hero(len(df), links))
    chosen = filters(df)
    with st.container(key="bar", horizontal=True, vertical_alignment="center", horizontal_alignment="distribute"):
        total = st.empty()
        view = st.segmented_control("顯示方式", [LIST, MAP], default=LIST, key="view", label_visibility="collapsed", required=True, bind="query-params")
        sort = store.NEWEST if on_map else st.selectbox("排序", sorts(), key="sort", label_visibility="collapsed", width=210, bind="query-params")
    found = store.search(df, **chosen, sort=sort)
    if view != MAP:
        total.html(ui.count(len(found)))
    if sort == store.BELOW or "低於行情" in chosen["wants"]:
        st.caption("這間房源的開價明顯偏低，可能有額外限制或資料誤植。看房前請先核對出租人身分。")
    if found.empty:
        st.html(ui.nothing(params()))
        return
    if view == MAP:
        map_section(df, found, chosen, bundle, total)
        st.html(ui.footer(updated))
        return
    count, here, items, kept = shown_count(repr((chosen, sort))), params(), [], favorites.saved()
    for _, line in found.head(count).iterrows():
        f = store.record(line)
        items.append(ui.row(f, rating_of(f, bundle), compare.warnings_of(f), ui.link(here, id=f["id"]), f["id"] in kept))
    st.html(ui.rows(items))
    st.caption("每月總支出含租金、管理費、水電、瓦斯和網路，以一人的平均用量估算。標示「起」的房源有費用未列出。開價已扣除補助的房源無法估算，設定總支出條件時不會列出。")
    if len(found) > count and count < 240 and st.button("瀏覽更多房源", key="more"):
        st.query_params["n"] = str(count + PAGE)
        st.rerun()
    st.html(ui.footer(updated))


def chart(figure, key, **more):
    return st.plotly_chart(figure, theme=None, config=market.CONFIG, key=key, **more)


def rent_budget():
    """搜尋時設定過的租金或總支出上限，行情頁拿來當預算。"""
    try:
        high = int(float(st.query_params.get_all("rent")[1]))
    except (IndexError, ValueError):
        high = store.RENT_MAX
    limits = [x for x in (high, total_limit()) if x and x < store.RENT_MAX]
    return max(3000, min(limits)) // 500 * 500 if limits else None


def market_page(df, bundle, updated):
    bound = {"bind": "query-params"}
    st.html('<h1 class="page">雙北租屋行情</h1>')
    with st.container(key="market_box"):
        a, b, c = st.columns([1.5, 1.1, 1.6], gap="medium")
        kind = a.segmented_control("房型", store.KINDS, default=rent_map.DEFAULT_KIND, key="look", required=True, **bound)
        city = b.segmented_control("縣市", ["雙北", *store.CITIES], default="雙北", key="where", required=True, **bound)
        city = None if city == "雙北" else city
        areas = sorted((df if not city else df[df["city"] == city])["district"].unique())
        chosen = c.multiselect("行政區", areas, key="areas", placeholder=ANY, **bound)
    whole = market.fair(df, kind, city)
    found = market.fair(df, kind, city, chosen)
    place = "、".join(chosen) or city or "雙北"
    if len(found) < 20:
        st.html(ui.note(f"{place}目前有 {len(found)} 間{kind}，樣本較少，暫時無法估算行情。試試其他房型或多選幾個行政區。"))
        return st.html(ui.footer(updated))
    s = market.summary(found["rent"])
    query = ui.link({**{k: v for k, v in params().items() if k not in ("page", "look", "where", "areas")}, "district": chosen}, kind=kind, city=city)
    st.html(ui.market_top(place, kind, s, query))
    if any(st.query_params.get_all(k) for k in ("walk", "ping", "station", "to", "want", "avoid", "mates")):
        st.caption("地點、房型和預算已沿用你的搜尋條件。坪數、捷運站等其他條件不影響行情，回到找房時仍會保留。")

    with section("rent", "預算內有哪些選擇？", f"{place}{kind}的每月開價分布。深色部分代表預算內的房源。"):
        big = kind == "整層住家"
        most = 100_000 if big else 40_000
        budget = st.slider("每月租金預算（元）", 3000, most, min(most, rent_budget() or (30_000 if big else advise.BUDGET)), 500, format="localized", key=f"can_pay_{kind}", width=420)
        share = market.affordable(found["rent"], budget)
        st.html(ui.lead(f"開價在 {budget:,} 元以內的房源共有 {int((found['rent'] <= budget).sum()):,} 間，占 {share * 100:.0f}%。"))
        chart(market.rent_chart(found["rent"], kind, budget), "rent_chart")
    with section("area", "哪一區的租金較低？", "圓點代表租金中位數，橫條涵蓋租金介於第 25 至第 75 百分位的房源。各區依中位數由低到高排列。"):
        by = st.segmented_control("看", ["每月租金", "每坪租金"], default="每月租金", key="by", required=True, label_visibility="collapsed")
        table = market.districts_table(whole, by == "每坪租金")
        unit = "元" if by == "每月租金" else "元／坪"
        if len(table) >= 2:
            low, high = table.iloc[0], table.iloc[-1]
            st.html(ui.lead(f"{kind}租金中位數最低的是{low['district']}，為 {low['middle']:,.0f} {unit}。最高的是{high['district']}，為 {high['middle']:,.0f} {unit}。"))
        chart(market.district_chart(table, chosen, unit), "area_chart")
        with st.expander("查看詳細數據"):
            st.html(ui.plain_table(["行政區", "中位數", "中間 50% 的範圍", "房源數"], [[x.district, f"{x.middle:,.0f}", f"{x.low:,.0f}～{x.high:,.0f}", f"{x.total:,}"] for x in table.itertuples()]))
        st.caption(f"僅列出至少有 {rent_map.ENOUGH} 間房源的行政區。" + ("" if chosen else "在頁面上方選取單一行政區，即可查看各路段行情。"))
    if chosen:
        with section("road", "哪個路段的租金較低？", f"{place}房源數最多的 {market.ROADS} 條路，巷弄內的房源併入所屬道路計算。"):
            table = market.roads_table(found)
            if len(table):
                chart(market.district_chart(table), "road_chart")
            st.caption(f"僅列出至少有 {rent_map.ENOUGH} 間房源的路段。各路段樣本有限，結果僅供參考。" if len(table) else f"目前各路段的房源都少於 {rent_map.ENOUGH} 間，暫時無法比較行情。")
    with section("far", "離捷運站越遠，租金越低嗎？", "步行時間依實際道路路線估算。"):
        table = market.walk_table(found)
        st.html(ui.lead(market.walk_words(table)))
        if len(table) >= 2:
            chart(market.walk_chart(table), "walk_chart", width=820)
    with section("size", "坪數和月租金有什麼關係？", "每個點代表一間房源，線條顯示整體趨勢。點選圓點即可查看房源詳情。"):
        here, trend = market.size_trend(found)
        st.html(ui.lead(market.size_words(trend)))
        picked = chart(market.size_chart(here, trend, lambda t: ui.title_of({"title": t, "kind": kind})[:24]), "size_chart", on_select="rerun", selection_mode="points")
        ids = [p["customdata"][0] for p in picked.selection.points if p.get("customdata")]
        line = df[df["id"].isin(ids[:1])]
        if len(line):
            f = store.record(line.iloc[0])
            with st.container(key="picked"):
                st.html(ui.pick(f, rating_of(f, bundle), ui.link(params(), id=f["id"]), f["id"] in favorites.saved()))
        if len(here) > market.DOTS:
            st.caption(f"圖中隨機顯示 {market.DOTS} 間房源。趨勢線依 {len(here):,} 間房源計算，已排除坪數或租金位居前 2% 的房源。")
    with section("floor", "不同樓層、有無電梯，租金差多少？", "依樓層比較有電梯與無電梯房源的租金中位數。"):
        table = market.floor_table(found)
        st.html(ui.lead(market.floor_words(found)))
        if len(table) >= 2:
            chart(market.floor_chart(table), "floor_chart", width=980)
        st.caption("比較時未排除坪數與屋齡差異，有電梯的房源通常也較新。若考慮頂樓加蓋，建議另行確認建物是否合法、是否有拆除風險，以及能否申請租補。")
    with section("kinds", "四種房型有什麼差異？", f"{place}的{'' if chosen else '所有'}房源。「註明可申請租補」代表刊登內容明確提及可申請的比例。未註明的房源仍可能符合資格。"):
        st.html(ui.kinds(market.kinds_table(market.fair(df, None, city, chosen)), kind))
    index = market.rent_index(APP_DB)
    if len(index) > 4:
        with section("index", "近年台北市的租金如何變化？", "台北市政府公布的住宅租金指數反映整體租金變化，未區分房型。"):
            first, last = index.iloc[0], index.iloc[-1]
            st.html(ui.lead(f"從 {market.season_name(first['season'])}到 {market.season_name(last['season'])}，租金指數上升 {(last['rent_index'] / first['rent_index'] - 1) * 100:.0f}%。"))
            chart(market.index_chart(index), "index_chart")
            st.caption("這是臺北市的資料，不含新北。資料來源：臺北市政府地政局，臺北市資料大平臺。")
    st.caption("除了租金指數，本頁數字都依虛構的示範房源計算，不代表實際行情。" if paths.FAKE else "行情依 591 刊登開價計算，未納入社會住宅及已扣除補助的房源。實際成交價可能有所不同。")
    st.html(ui.footer(updated))


def cost_inputs(homes):
    """試算用的假設。綁在網址上，看別間時會沿用。"""
    bound = {"bind": "query-params"}
    a, b, c, d = st.columns(4, gap="medium")
    normal = a.slider("平常每月用電（度）", 0, 500, costs.NORMAL, 10, key="kwh", help="以一人估算，較少開冷氣時，每月約用 50～120 度電。", **bound)
    summer = b.slider("夏天每月用電（度）", 0, 800, costs.SUMMER, 10, key="hot", help="以一人估算，每天開冷氣時，每月約用 200～370 度電。", **bound)
    extra = c.number_input("每月交通及其他費用", 0, 50_000, 0, 100, key="extra", help="可填入每月通勤、洗衣、停車等費用，系統會一併計入總支出。", **bound)
    people = 1
    if any(f["kind"] == "整層住家" for f in homes):
        people = d.number_input("整層合租人數", 1, 10, 1, key="share", help="僅適用於整層住家。租金、押金及其他費用會依人數平均分攤。", **bound)
    return dict(normal=normal, summer=summer, people=int(people), extra=int(extra))


def cost_section(f):
    with st.container(key="cost_inputs"):
        settings = cost_inputs([f])
    month = costs.monthly(f, **settings)
    st.html(ui.cost_box(f, month, costs.move_in(f, month["people"])))


def search_link(budget, aid):
    """只看每月總支出在預算內的。要先扣租補再比的，由推薦頁處理，因為每一區能領的金額不同。"""
    keep = {k: v for k, v in params().items() if k not in ("page", "id", "n", "rent", "care", "need")}
    if aid:
        return ui.link(keep, page="match")
    return ui.link(keep, total=max(store.TOTAL_MIN, budget // store.TOTAL_STEP * store.TOTAL_STEP) if budget < store.RENT_MAX else None, sort=store.CHEAPEST)


def advice_section(homes, settings):
    """幫你選：替收藏的房源排名。"""
    with st.container(key="advice_box"):
        mode, custom = care_input()
        a, b = st.columns([1, 2], gap="medium", vertical_alignment="bottom")
        budget, aid = budget_input(a), aid_input(b)
        need, ask, hint = need_input()
    weights = advise.weights_for(mode, custom)
    ranked = advise.rank(homes, weights, budget, aid, settings)
    if over := advise.all_over(ranked):
        st.html(ui.over_budget(*over, search_link(budget, aid)))
    show_advice(ranked, weights, budget, need, ask, hint, advise.switches(homes, weights, budget, aid, settings))


def care_input():
    mode = st.segmented_control("找房時，你最在意什麼？", list(advise.MODES), default=advise.EVEN, key="care", required=True, bind="query-params")
    custom = None
    if mode == advise.CUSTOM:
        custom = {k: c.slider(k, 0, 10, round(w / 5), key=f"w_{k}") for c, (k, w) in zip(st.columns(5, gap="medium"), advise.WEIGHTS.items())}
        if not any(custom.values()):
            st.caption("各項比重皆為 0，目前採用預設比重。")
    return mode, custom


def need_input():
    c, d = st.columns([2, 1], gap="medium", vertical_alignment="bottom")
    need = "" if ai_closed() else c.text_input("還有哪些租屋需求？（選填）", key="need", max_chars=100, placeholder="例如：想養貓、不想和太多人共用衛浴")
    return need, d.container(key="ask_box"), st.container()


def show_advice(ranked, weights, budget, need, ask, hint, swaps=(), kept=None):
    """排名和理由。排名由程式算，按了按鈕才會把條件傳給 AI。"""
    asked = st.session_state.pop("ask_advice", False)
    args = (ranked, weights, budget, need)
    # 沒按按鈕時只讀存檔，不會把內容傳出去
    said, message = advise.explain(*args, key="cached", call=cached_only)
    if asked and not said:
        with st.spinner("AI 正在整理推薦理由，約需 5～20 秒"):
            said, message = advise.explain(*args)
        if not said:
            st.warning(f"{message}以下先顯示系統整理的推薦理由。")
    if said and message:
        st.caption(message)
    st.html(ui.advice(ranked, said, params(), [(advise.plain_reason(x), advise.plain_watch(x)) for x in ranked], swaps, kept))
    if ai_closed():
        hint.caption("示範版未開放 AI 推薦理由，以下由系統依評分整理。")
    elif said:
        hint.caption("下方是 AI 整理的推薦理由。調整條件或補充需求後，可重新產生說明。")
    else:
        ask.button("查看 AI 推薦理由", key="ask", type="primary", on_click=lambda: st.session_state.update(ask_advice=True))
        hint.caption(advise.PRIVACY_NOTE + (f"每次提供前 {advise.MOST} 名的推薦理由。" if len(ranked) > advise.MOST else ""))
    labels = [advise.named(k, ranked) for k in weights]
    with st.expander("評分方式與雷達圖"):
        st.html(ui.radars(ranked[:advise.MOST], list(weights), labels))
        st.html(ui.score_table(ranked, weights, labels))
        near = "通勤時間在 15 分鐘內得 100 分，60 分鐘以上得 0 分。" if "通勤" in labels else "步行至捷運站在 5 分鐘內得 100 分，20 分鐘以上得 0 分。"
        st.caption("各項滿分 100 分，依你設定的比重加權後加總。預算方面，每月支出不超過預算的一半得 100 分，剛好用完預算得 60 分，超出預算三成得 0 分。"
                   f"超出預算三成以上的房源不列為優先推薦，一律排在其他房源之後。{near}每人空間達 12 坪得 100 分，2 坪以下得 0 分。"
                   "設備依冷氣、冰箱、洗衣機、床、衣櫃、陽台、電梯及對外窗的項目數計分。安心分數依避雷分析結果扣分。")


def match_page(df, bundle, updated):
    """全站推薦：不用先收藏，填條件就從所有房源裡挑。"""
    st.html('<h1 class="page">幫你選房</h1>' + ui.note(f"填好預算和在意的條件，系統會從全站 {len(df):,} 間房源中，挑出最適合你的 {recommend.SHOWN} 間。"))
    pool = recommend.eligible(df, bundle["bands"])
    chosen = filters(pool, by_budget=True)
    budget, aid = chosen["total"], chosen["aid"]
    with st.container(key="advice_box"):
        mode, custom = care_input()
        need, ask, hint = need_input()
    weights = advise.weights_for(mode, custom)
    found = pool[store.match(pool, **chosen)]
    if found.empty:
        rest = pool[store.match(pool, **{**chosen, "total": None})]
        lowest = (rest["monthly"] - (rest["monthly_grant"] if aid else 0)).min() if len(rest) else None
        st.html(ui.no_match(budget, lowest, params()))
        return st.html(ui.footer(updated))
    ranked = recommend.top(found, weights, budget, aid)
    with section("match", f"最適合你的 {len(ranked)} 間", f"符合預算和條件的房源共有 {len(found):,} 間，以下依評分由高到低排列。社會住宅、開價已扣除補助，以及開價明顯偏低的房源不列入推薦。"):
        show_advice(ranked, weights, budget, need, ask, hint, kept=favorites.saved())
    st.html(ui.footer(updated))


SAMPLE = """近捷運溫馨小套房，走路 5 分鐘到站，生活機能超方便！
租金 9,500 元，押金三個月，水費 200 元，電費一度 6.5 元，冷氣另計。
房間在五樓，爬樓梯當運動，空氣好視野佳。
採光自然，窗戶面走道，冬暖夏涼。
限正職上班族，不可開伙、不可養寵物，恕不提供租補及報稅。
喜歡的話可以先匯款付訂再安排看房，手慢無！"""
UNSET = "不確定"


def check_page(df, bundle, updated):
    """AI 避雷助手：貼上任何平台的租屋描述。內容只留在這次瀏覽，不寫進網址。"""
    st.html('<h1 class="page">AI 避雷助手</h1>' + ui.note("在其他平台看到喜歡的房子？貼上房源描述，幫你找出費用、限制和容易忽略的細節。"))
    with st.container(key="check_box"):
        text = st.text_area("房源描述", key="paste", height=220, max_chars=risk_ai.MAX_CHARS, placeholder="貼上房東寫的完整內容，例如租金、押金、水電費、設備和入住規定。請貼文字，系統不會開啟連結。")
        a, b, c = st.columns(3, gap="medium")
        rent = a.number_input("每月租金（選填）", 0, 300_000, 0, 500, key="paste_rent", help="填寫後會估算每月總支出。")
        kind = b.selectbox("房型（選填）", [UNSET, *store.KINDS], key="paste_kind")
        areas = df.groupby("city")["district"].unique()
        area = c.selectbox("行政區（選填）", [UNSET, *(f"{city}{x}" for city in store.CITIES if city in areas for x in sorted(areas[city]))], key="paste_area", help="填寫租金、房型和行政區後，會和同區行情比較。")
        with st.container(key="check_buttons", horizontal=True):
            go = st.button("開始分析", key="check_go", type="primary")
            st.button("填入範例", key="check_sample", on_click=lambda: st.session_state.update(paste=SAMPLE, paste_rent=9500, paste_kind="獨立套房"))
        st.caption("示範版未開放 AI 分析，貼上的內容由系統規則檢查。" if ai_closed() else
                   "點選「開始分析」後，描述會傳送至 Google Gemini，電話、LINE 和 Email 會先遮蔽。免費版可能將內容用於改善產品，請勿貼上姓名等個人資料。網站不會保存你貼上的原文。")
    given = (text.strip(), rent, kind, area)
    if go:
        st.session_state["checked"] = None
        if len(text.strip()) < 15:
            st.warning("請先貼上房源描述，至少 15 個字。")
        elif not risk_ai.has_words(text):
            st.warning("目前只有連結，系統不會開啟網頁。請複製房源描述的文字再貼上。")
        else:
            fields = {} if kind == UNSET else {"kind": kind}
            with st.spinner("正在分析房源描述，約需 5～20 秒"):
                report, message = risk_ai.analyze(text, "", fields)
            st.session_state["checked"] = given, report, "" if ai_closed() else message
    if not st.session_state.get("checked"):
        return st.html(ui.footer(updated))
    (text, rent, kind, area), report, message = st.session_state["checked"]
    if given != st.session_state["checked"][0]:
        st.caption("內容已修改，以下仍是上一次的分析結果。點選「開始分析」即可更新。")
    if message:
        st.warning(message)
    with section("found", "分析結果", "每一項都附上原文，方便你自行核對。" + ("" if report.engine == "規則分析" else "標示「AI 判讀」的項目由 AI 補充，引用的句子已確認出現在原文中。")):
        st.html(f'<p class="lead">{ui.e(report.summary)}</p>' + ui.findings(report) + ui.side_lists(report) + ui.tips(report))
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
    st.html(f'<h1 class="page">我的收藏{f"（{len(kept)}）" if kept else ""}</h1>')
    if not kept:
        st.html('<p class="quiet">目前還沒有收藏的房源。找到喜歡的房源時，點選照片右上角的愛心，就能在這裡查看。<a href="?">去找房</a></p>')
    side = [f for f in homes if kept[f["id"]]["compared"]]
    settings = None
    if len(homes) >= 2:
        with section("advice", "幫你挑房", "依照你重視的條件，為收藏的房源評分並排序。"):
            spot = st.container(key="advice_spot")      # 要用到下面填的用電量，所以先留位置
    if len(side) >= 2:
        with section("compare", f"並排比較 {len(side)} 間房源", "藍底標示該項目中表現最佳的房源。未提供的資訊不納入比較。"):
            with st.container(key="cost_inputs"):
                settings = cost_inputs(homes)
            groups, silent = compare.table(side, [rating_of(f, bundle) for f in side], [compare.warnings_of(f) for f in side], settings)
            st.html(ui.comparison(side, groups, silent, kept, here))
            st.html(ui.cost_compare(side, [costs.monthly(f, **settings) for f in side]))
    elif homes:
        st.html(ui.note(f"選取 2～{favorites.MOST} 間房源，即可並排比較租金、行情、租補和室友資訊。"))
    if len(homes) >= 2:
        with spot:
            advice_section(homes, settings)
    if homes:
        with section("saved", f"可查看房源（{len(homes)}）", "依收藏時間由新到舊排列。"):
            st.html(ui.rows([ui.row(f, rating_of(f, bundle), compare.warnings_of(f), ui.link(here, id=f["id"]), True, ui.compare_button(f, f in side)) for f in homes]))
    lost = [(n, x) for n, x in kept.items() if n not in lines]
    if lost:
        with section("lost", f"暫時無法查看（{len(lost)}）", "這些房源可能已下架，或未收錄在本次更新中。"):
            st.html(ui.gone(lost))
            st.button("清除失效收藏", key="clear_lost", on_click=favorites.remove, args=([n for n, _ in lost],))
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
        has_ai = report.engine != "規則分析"
        st.session_state[asked] = False
        if not has_ai:
            st.warning(message)
    st.html(f'<p class="lead">{ui.e(report.summary)}</p>' + ui.findings(report))
    if ai_closed():
        st.caption("示範版未開放 AI 分析，以上依系統規則整理。")
    elif not has_ai:
        st.button("重新分析房源描述", key=f"ask_{f['id']}", on_click=lambda: st.session_state.update({asked: True}))
        st.caption(risk_ai.PRIVACY_NOTE)
    st.html(ui.side_lists(report))
    return report


def checklist_section(f, report):
    groups = checklist.build(f, report)
    with st.container(key="checklist"):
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
    here = {k: v for k, v in params().items() if k not in ("id", "page", "n")}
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
    return {"": ui.link(clean(find)), "cost": ui.link(clean(find), sort=store.CHEAPEST, view=None), "market": ui.link(clean(trend), page="market"),
            **{k: ui.link(clean(find), page=k) for k in ("match", "check", "saved")}}


PARTS = [("price", "價錢"), ("subsidy", "租補"), ("cost", "每月花費"), ("mates", "室友"), ("risk", "要注意的"), ("facts", "費用條件"), ("walk", "看房清單")]


def detail_page(df, bundle, number, updated):
    here = params()
    st.html(f'<a class="back" href="{ui.e(ui.link(here, id=None))}">{BACK.get((here.get("page") or [""])[0], "回到搜尋結果")}</a>')
    match = df[df["id"] == number] if number is not None else df.iloc[:0]
    if match.empty:
        st.html('<p class="quiet">暫時找不到這間房源，可能已下架。</p>')
        return
    f = store.record(match.iloc[0])
    rating = rating_of(f, bundle)
    with st.container(key="photos"):
        st.html(ui.gallery(f))
        total = len(store.photos(f))
        if total > 1 and st.button(f"查看全部 {total} 張照片", key="album"):
            album(f)
    aid, mates = subsidy.notice(f), roommates.read(f)
    shared = f["kind"] in roommates.SHARED or bool(mates["quotes"])
    st.html(ui.summary(f) + ui.jump([x for x in PARTS if shared or x[0] != "mates"]))
    left, right = st.container(key="body").columns([1.9, 1], gap="large")
    with right, st.container(key="card"):
        st.html(ui.price_card(f, rating, aid))
        kept = f["id"] in favorites.saved()
        st.button("已收藏，點選即可取消" if kept else "收藏房源", key="keep", width="stretch", on_click=favorites.toggle, args=(f["id"], int(f["rent"]), f["title"]))
        if not paths.FAKE:
            st.link_button("前往 591 查看原始刊登", f["url"], key="source", type="primary", width="stretch")
    with left:
        notice = social_housing.notice(f["social_housing"], f["city"])
        if notice:
            st.html(ui.social(notice))
        with section("price", "這間的開價符合行情嗎？", ""):
            st.html(ui.ruler(f, rating))
            if rating == predict.LABELS[0]:
                st.caption("開價明顯偏低，可能有額外限制或資料誤植。付訂金前，請先核對出租人身分與房屋權狀。")
            if rating in predict.LABELS:
                st.html(ui.reasons(*explain.price_reasons(bundle, f)))
                st.caption("預估範圍依雙北房源的刊登價格推算，約涵蓋六成同房型房源的開價。實際成交價可能不同。")
        with section("subsidy", "這間可以申請租補嗎？", "「租補」是政府提供的租金補貼，符合資格的學生也能申請。"):
            st.html(ui.subsidy_box(aid))
        with section("cost", "每月大概要花多少錢？", "除了租金，也一併估算其他支出。你可以依自己的用電習慣調整度數。"):
            cost_section(f)
        if shared:
            with section("mates", "室友與合住資訊", "以下資訊整理自刊登時的房源描述，入住情況可能已有變動。"):
                st.html(ui.mates_box(mates))
        with section("risk", "看房前有哪些事要留意？", ui.words("系統會比對房源描述與 591 刊登欄位，並附上各項提醒的原文依據。")):
            report = risk_section(f, rating)
        with section("facts", "費用和條件", "空白欄位會顯示「未提供」。" if paths.FAKE else "以下為 591 的刊登資訊，空白欄位會顯示「未提供」。"):
            st.html(ui.facts(f))
        with section("walk", "看房清單", "這份清單已依房源條件調整，看房時可以逐項核對。"):
            checklist_section(f, report)
            with st.expander("房源描述原文"):
                st.text(risk.mask(f["description"] or "暫無房源描述"))
    others = similar.find_similar(f, df)
    if len(others):
        near = [store.record(x) for _, x in others.iterrows()]
        with section("near", "附近的相似房源", similar.compare(f, others)):
            st.html(ui.similar_rows(near, [similar.differences(f, o) for o in near], here))
    st.html(ui.footer(updated))


PAGES = {"saved": saved_page, "market": market_page, "match": match_page, "check": check_page}


def main():
    st.set_page_config("RentWise 租得懂", page_icon=str(ui.ICON_FILE), layout="wide", initial_sidebar_state="collapsed")
    st.html(f"<style>{ui.CSS_FILE.read_text(encoding='utf-8')}</style>")
    st.html(ui.brand())
    if paths.FAKE:
        st.html(ui.demo_note())
    if not APP_DB.exists() or not MODEL_FILE.exists():
        st.error("目前尚無房源資料。請先執行 `uv run python -m rentwise.update`，再重新整理頁面。")
        return
    changed = APP_DB.stat().st_mtime
    df, bundle = listings(changed), model(MODEL_FILE.stat().st_mtime)
    updated = datetime.fromtimestamp(changed, TAIPEI).strftime("%Y/%m/%d %H:%M")
    card_actions(df)
    df = with_commute(df, changed)
    here, links = None if "id" in st.query_params else st.query_params.get("page", ""), page_links()
    st.html(ui.nav(len(favorites.saved()), here, links))
    if "id" in st.query_params:
        text = st.query_params["id"]
        detail_page(df, bundle, int(text) if text.isdecimal() and len(text) < 16 else None, updated)
    elif here in PAGES:
        PAGES[here](df, bundle, updated)
    else:
        search_page(df, bundle, updated, links)


main()
