"""RentWise 租得懂。執行：uv run streamlit run app.py"""

from contextlib import contextmanager
from datetime import datetime

import streamlit as st

from rentwise import advise, checklist, compare, costs, explain, favorites, market, predict, rent_map, risk, risk_ai, roommates, similar, social_housing, store, subsidy, ui
from rentwise.paths import APP_DB, MODEL_FILE, ROOT

PAGE = 12
ANY = "不限"
BACK = {"saved": "回到收藏", "market": "回到行情"}
WALKS = {ANY: None, "5 分鐘內": 5, "10 分鐘內": 10, "15 分鐘內": 15, "20 分鐘內": 20}
PINGS = {ANY: 0, "5 坪以上": 5, "8 坪以上": 8, "10 坪以上": 10, "15 坪以上": 15, "20 坪以上": 20, "30 坪以上": 30}


@st.cache_resource(max_entries=1, show_spinner="讀取房源中")
def listings(changed):
    return store.load(APP_DB)


@st.cache_resource(max_entries=1, show_spinner=False)
def model(changed):
    return predict.load_model()


def rating_of(f, bundle):
    return predict.rate(f["rent"], f["predicted_rent"], f["kind"], bundle["bands"], f["social_housing"])


@st.cache_resource(show_spinner=False)
def listener(changed):
    return st.components.v2.component("card_actions", html="<span hidden></span>", js=(ROOT / "assets" / "actions" / "actions.js").read_text(encoding="utf-8"),
                                      isolate_styles=False)


def card_actions(df):
    """讓卡片上的愛心和比較鈕有作用。"""
    def done():
        message = favorites.act(st.session_state["actions"].get("act"), df)
        if message:
            st.toast(message)

    with st.container(key="actions_box"):
        listener((ROOT / "assets" / "actions" / "actions.js").stat().st_mtime)(key="actions", on_act_change=done)


def params():
    return {k: st.query_params.get_all(k) for k in st.query_params}


def rent_label():
    """租金按鈕上的文字。第一次開頁時滑桿還沒建立，先看網址。"""
    try:
        low, high = st.session_state.get("rent") or [int(float(x)) for x in st.query_params.get_all("rent")]
    except ValueError:
        return ANY
    if high >= store.RENT_MAX:
        return f"{low:,} 元以上" if low > 0 else ANY
    return f"{low:,}～{high:,} 元" if low > 0 else f"{high:,} 元以下"


def filters(df):
    """搜尋條件。都綁在網址上，看完詳細頁回來條件還在。"""
    bound = {"bind": "query-params"}
    with st.container(key="search"):
        a, b, c, d = st.columns([1, 1.6, 1.6, 1.3])
        city = a.selectbox("縣市", [ANY, *store.CITIES], key="city", **bound)
        city = None if city == ANY else city
        names = df["district"] if city is None else df.loc[df["city"] == city, "district"]
        districts = b.multiselect("行政區", names.value_counts().index.tolist(), key="district", placeholder=ANY, **bound)
        kinds = c.multiselect("房型", store.KINDS, key="kind", placeholder=ANY, **bound)
        d.html('<p class="field">每月租金</p>')
        with d.popover(rent_label(), key="rent_box", width="stretch"):
            rent = st.slider("每月租金", 0, store.RENT_MAX, (0, store.RENT_MAX), store.RENT_STEP, format="localized", key="rent",
                             help="拉到最右邊就是不設上限", **bound)
    with st.container(key="quick", horizontal=True, vertical_alignment="center"):
        wants = st.pills("一定要", list(store.WANTS), selection_mode="multi", key="want", label_visibility="collapsed", **bound)
        with st.popover("室友", key="mates_box"):
            mates = st.pills("現在的室友", roommates.GROUPS, selection_mode="multi", key="mates", **bound)
            st.caption("只有雅房、分租套房這類合住的房子才有。多數房東沒寫，選了會少很多間。")
        with st.popover("更多條件", key="more_box"):
            stations = st.multiselect("捷運站", sorted(df["walk_station"].dropna().unique()), key="station", placeholder=ANY, **bound)
            walk = st.selectbox("走到捷運", list(WALKS), key="walk", **bound)
            ping = st.selectbox("坪數", list(PINGS), key="ping", **bound)
            avoids = st.pills("不要", list(store.AVOIDS), selection_mode="multi", key="avoid", **bound)
            st.caption("上面一排是「一定要有」，房東沒寫的不會列出來。")
    chosen = dict(city=city, districts=districts, kinds=kinds, rent=rent, stations=stations, walk_minutes=WALKS[walk], min_ping=PINGS[ping],
                  wants=wants, avoids=avoids, mates=mates)
    hidden = [("mates", x, f"室友{x}") for x in mates] + [("station", x, f"{x}站") for x in stations] + [("avoid", x, f"不要{x}") for x in avoids]
    hidden += [("walk", walk, f"走到捷運 {walk}")] * (walk != ANY) + [("ping", ping, ping)] * (ping != ANY)
    if city or districts or kinds or wants or hidden or rent != (0, store.RENT_MAX):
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
        kind = st.segmented_control("看哪一種房型", kinds, default=start, key="look", required=True, bind="query-params")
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


def search_page(df, bundle, updated):
    on_map = st.query_params.get("view") == MAP
    if not on_map:
        st.html(ui.hero(len(df)))
    chosen = filters(df)
    with st.container(key="bar", horizontal=True, vertical_alignment="center", horizontal_alignment="distribute"):
        total = st.empty()
        view = st.segmented_control("看法", [LIST, MAP], default=LIST, key="view", label_visibility="collapsed", required=True, bind="query-params")
        sort = store.NEWEST if on_map else st.selectbox("排序", list(store.SORTS), key="sort", label_visibility="collapsed", width=190, bind="query-params")
    found = store.search(df, **chosen, sort=sort)
    if view != MAP:
        total.html(ui.count(len(found)))
    if sort == store.BELOW or "低於行情" in chosen["wants"]:
        st.caption("開價低很多，有時是資料有誤或另有限制，看房前先核對房東身分。")
    if found.empty:
        st.html('<p class="quiet">沒有符合的房源。放寬租金或行政區，或<a href="?">清除全部條件</a>。</p>')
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
    if len(found) > count and count < 240 and st.button("看更多房源", key="more"):
        st.query_params["n"] = str(count + PAGE)
        st.rerun()
    st.html(ui.footer(updated))


def chart(figure, key, **more):
    return st.plotly_chart(figure, theme=None, config=market.CONFIG, key=key, **more)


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
        st.html(ui.note(f"{place}只有 {len(found)} 間{kind}，太少了，看不出行情。換一種房型或多選幾個區。"))
        return st.html(ui.footer(updated))
    s = market.summary(found["rent"])
    query = ui.link({"district": chosen}, kind=kind, city=city)
    st.html(ui.market_top(place, kind, s, query))

    with section("rent", "我的預算租得到嗎", f"{place}{kind}每月開價的分布。深色是預算內的。"):
        big = kind == "整層住家"
        budget = st.slider("每月租金預算（元）", 3000, 100_000 if big else 40_000, 30_000 if big else advise.BUDGET, 500, format="localized", key=f"can_pay_{kind}", width=420)
        share = market.affordable(found["rent"], budget)
        st.html(ui.lead(f"{budget:,} 元以內的有 {int((found['rent'] <= budget).sum()):,} 間，占 {share * 100:.0f}%。"))
        chart(market.rent_chart(found["rent"], kind, budget), "rent_chart")
    with section("area", "哪一區比較便宜", "圓點是中間價，橫條是中間一半房源的範圍，便宜的在上面。"):
        by = st.segmented_control("看", ["每月租金", "每坪租金"], default="每月租金", key="by", required=True, label_visibility="collapsed")
        table = market.districts_table(whole, by == "每坪租金")
        unit = "元" if by == "每月租金" else "元／坪"
        if len(table) >= 2:
            low, high = table.iloc[0], table.iloc[-1]
            st.html(ui.lead(f"{kind}最便宜的是{low['district']}，中間價 {low['middle']:,.0f} {unit}；最貴的是{high['district']}，{high['middle']:,.0f} {unit}。"))
        chart(market.district_chart(table, chosen, unit), "area_chart")
        with st.expander("看數字"):
            st.html(ui.plain_table(["行政區", "中間價", "一半落在", "間數"], [[x.district, f"{x.middle:,.0f}", f"{x.low:,.0f}～{x.high:,.0f}", f"{x.total:,}"] for x in table.itertuples()]))
        st.caption(f"少於 {rent_map.ENOUGH} 間的區不列。" + ("" if chosen else "在最上面選一個行政區，就能再看各路段。"))
    if chosen:
        with section("road", "哪條路比較便宜", f"{place}房源最多的 {market.ROADS} 條路，巷弄算在同一條路裡。"):
            table = market.roads_table(found)
            if len(table):
                chart(market.district_chart(table), "road_chart")
            st.caption(f"只列 {rent_map.ENOUGH} 間以上的路段。同一條路的間數不多，當參考就好。" if len(table) else f"沒有一條路有 {rent_map.ENOUGH} 間以上，看不出行情。")
    with section("far", "離捷運遠一點，會便宜多少", "走路時間是沿著實際道路算的。"):
        table = market.walk_table(found)
        st.html(ui.lead(market.walk_words(table)))
        if len(table) >= 2:
            chart(market.walk_chart(table), "walk_chart", width=820)
    with section("size", "大一點要多付多少", "每個點是一間房源，線是平均的趨勢。點一下可以看那間房。"):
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
            st.caption(f"房源太多，隨機畫 {market.DOTS} 間。趨勢是用 {len(here):,} 間算的，最大和最貴的 2% 沒有算進去。")
    with section("floor", "樓層和電梯差多少", "每一層的中間價，有電梯和沒電梯分開看。"):
        table = market.floor_table(found)
        st.html(ui.lead(market.floor_words(found)))
        if len(table) >= 2:
            chart(market.floor_chart(table), "floor_chart", width=980)
        st.caption("沒有扣掉坪數和屋齡的差別，有電梯的房子通常也比較新。頂樓加蓋多半是違建，可能被拆，也比較難申請租補。")
    with section("kinds", "四種房型差在哪", f"{place}的{'' if chosen else '所有'}房源。「寫明可租補」是房東有寫的比例，沒寫不代表不行。"):
        st.html(ui.kinds(market.kinds_table(market.fair(df, None, city, chosen)), kind))
    index = market.rent_index(APP_DB)
    if len(index) > 4:
        with section("index", "台北的租金這幾年漲多少", "台北市政府公布的住宅租金指數，看的是整體漲跌，不分房型。"):
            first, last = index.iloc[0], index.iloc[-1]
            st.html(ui.lead(f"從 {market.season_name(first['season'])}到 {market.season_name(last['season'])}，漲了 {(last['rent_index'] / first['rent_index'] - 1) * 100:.0f}%。"))
            chart(market.index_chart(index), "index_chart")
            st.caption("這是臺北市的資料，不含新北。資料來源：臺北市政府地政局，臺北市資料大平臺。")
    st.caption("行情都是用 591 的「開價」算的，不是成交價。社會住宅和已經扣掉補助的開價沒有算進去。")
    st.html(ui.footer(updated))


def cost_inputs(homes):
    """試算用的假設。綁在網址上，看別間時會沿用。"""
    bound = {"bind": "query-params"}
    a, b, c, d = st.columns(4, gap="medium")
    normal = a.slider("平常每月用電（度）", 0, 500, costs.NORMAL, 10, key="kwh", help="一個人的用量。不常開冷氣大約 50 到 120 度。", **bound)
    summer = b.slider("夏天每月用電（度）", 0, 800, costs.SUMMER, 10, key="hot", help="一個人的用量。每天開冷氣大約 200 到 370 度。", **bound)
    extra = c.number_input("每月交通和其他", 0, 50_000, 0, 100, key="extra", help="通勤、洗衣、停車等，填了會加進總額。", **bound)
    people = 1
    if any(f["kind"] == "整層住家" for f in homes):
        people = d.number_input("整層幾個人分", 1, 10, 1, key="share", help="只影響整層住家，租金、押金和費用都會平分。", **bound)
    return dict(normal=normal, summer=summer, people=int(people), extra=int(extra))


def cost_section(f):
    with st.container(key="cost_inputs"):
        settings = cost_inputs([f])
    month = costs.monthly(f, **settings)
    st.html(ui.cost_box(f, month, costs.move_in(f, month["people"])))


def advice_section(homes, settings):
    """幫你選。排名由程式算，按了按鈕才會把條件傳給 AI。"""
    bound = {"bind": "query-params"}
    with st.container(key="advice_box"):
        mode = st.segmented_control("你最在意什麼", list(advise.MODES), default=advise.EVEN, key="care", required=True, **bound)
        a, b = st.columns([1, 2], gap="medium", vertical_alignment="bottom")
        budget = a.number_input("每月預算（元）", 3000, 200_000, advise.BUDGET, 500, key="budget", help="包含水電等費用。合租整層的話，填你自己要付的。", **bound)
        aid = b.checkbox("我會申請租補，先扣掉補助再比", key="aid", help="用單身、未滿 40 歲的最高金額算，實際要看審查結果。", **bound)
        custom = None
        if mode == advise.CUSTOM:
            custom = {k: c.slider(k, 0, 10, round(w / 5), key=f"w_{k}") for c, (k, w) in zip(st.columns(5, gap="medium"), advise.WEIGHTS.items())}
            if not any(custom.values()):
                st.caption("全部都是 0，先用預設的比重。")
        c, d = st.columns([2, 1], gap="medium", vertical_alignment="bottom")
        need = c.text_input("還有其他在意的事嗎（可不填）", key="need", max_chars=100, placeholder="例如：想養貓、不想和太多人共用衛浴")
        ask, hint = d.container(key="ask_box"), st.container()
    weights = advise.weights_for(mode, custom)
    ranked = advise.rank(homes, weights, budget, aid, settings)
    asked = st.session_state.pop("ask_advice", False)
    args = (ranked, weights, budget, need)
    # 沒按按鈕時只讀存檔，不會把內容傳出去
    said, message = advise.explain(*args, key="cached", call=cached_only)
    if asked and not said:
        with st.spinner("AI 正在整理理由，約 5 到 20 秒"):
            said, message = advise.explain(*args)
        if not said:
            st.warning(f"{message}下面先顯示程式整理的理由。")
    if said and message:
        st.caption(message)
    st.html(ui.advice(ranked, said, params(), [(advise.plain_reason(x), advise.plain_watch(x)) for x in ranked],
                      advise.switches(homes, weights, budget, aid, settings)))
    if said:
        hint.caption("AI 說明在下面。改了條件或這句話，就可以再請 AI 說明一次。")
    else:
        ask.button("請 AI 說明理由", key="ask", type="primary", on_click=lambda: st.session_state.update(ask_advice=True))
        hint.caption(advise.PRIVACY_NOTE + (f"一次說明前 {advise.MOST} 名。" if len(ranked) > advise.MOST else ""))
    with st.expander("分數怎麼算，和各項雷達圖"):
        st.html(ui.radars(ranked[:advise.MOST], list(weights)))
        st.html(ui.score_table(ranked, weights))
        st.caption("每一項 0 到 100 分，乘上比重再加總。價錢：每月實際支出在預算一半以下 100 分，剛好在預算上 60 分，超過三成 0 分。"
                   "近捷運：走路 5 分鐘以內 100 分，20 分鐘以上 0 分。空間：每人 12 坪以上 100 分，2 坪以下 0 分。"
                   "設備：看冷氣、冰箱、洗衣機、床、衣櫃、陽台、電梯、對外窗有幾項。安心：依避雷分析的結果扣分。")


def saved_page(df, bundle, updated):
    kept, here = favorites.saved(), params()
    lines = {x["id"]: store.record(x) for _, x in df[df["id"].isin(kept)].iterrows()}
    homes = [lines[n] for n in kept if n in lines]
    st.html(f'<h1 class="page">收藏{f" {len(homes)} 間" if homes else ""}</h1>')
    if not kept:
        st.html('<p class="quiet">還沒有收藏。看到喜歡的房源，按照片右上角的愛心，就會出現在這裡。<a href="?">去找房</a></p>')
    side = [f for f in homes if kept[f["id"]]["compared"]]
    settings = None
    if len(homes) >= 2:
        with section("advice", "幫你選", "照你在意的事，替收藏的房源算分數、排順序。"):
            spot = st.container(key="advice_spot")      # 要用到下面填的用電量，所以先留位置
    if len(side) >= 2:
        with section("compare", f"並排比 {len(side)} 間", "藍底是這一項最好的。沒寫的不比，也不猜。"):
            with st.container(key="cost_inputs"):
                settings = cost_inputs(homes)
            groups, silent = compare.table(side, [rating_of(f, bundle) for f in side], [compare.warnings_of(f) for f in side], settings)
            st.html(ui.comparison(side, groups, silent, kept, here))
            st.html(ui.cost_compare(side, [costs.monthly(f, **settings) for f in side]))
    elif homes:
        st.html(ui.note(f"放 2 到 {favorites.MOST} 間進比較，就會並排列出租金、行情、租補和室友。"))
    if len(homes) >= 2:
        with spot:
            advice_section(homes, settings)
    if homes:
        with section("saved", "全部收藏", "最近收藏的在前面。"):
            st.html(ui.rows([ui.row(f, rating_of(f, bundle), compare.warnings_of(f), ui.link(here, id=f["id"]), True, ui.compare_button(f, f in side)) for f in homes]))
    lost = [(n, x) for n, x in kept.items() if n not in lines]
    if lost:
        st.html(ui.gone(lost))
    st.html(ui.footer(updated))


def cached_only(prompt, key):
    raise risk_ai.AiUnavailable("")


@contextmanager
def section(key, title, text):
    with st.container(key=f"part_{key}"):
        st.html(ui.section(title, text))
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
        with st.spinner("AI 正在讀房東的描述，約 5 到 20 秒"):
            report, message = risk_ai.analyze(*args)
        has_ai = report.engine != "規則分析"
        st.session_state[asked] = False
        if not has_ai:
            st.warning(message)
    st.html(f'<p class="lead">{ui.e(report.summary)}</p>' + ui.findings(report))
    if not has_ai:
        st.button("用 AI 再讀一次描述", key=f"ask_{f['id']}", on_click=lambda: st.session_state.update({asked: True}))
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


def detail_page(df, bundle, number, updated):
    here = params()
    st.html(f'<a class="back" href="{ui.e(ui.link(here, id=None))}">{BACK.get((here.get("page") or [""])[0], "回到搜尋結果")}</a>')
    match = df[df["id"] == number] if number is not None else df.iloc[:0]
    if match.empty:
        st.html('<p class="quiet">找不到這間房源，可能已經下架。</p>')
        return
    f = store.record(match.iloc[0])
    rating = rating_of(f, bundle)
    with st.container(key="photos"):
        st.html(ui.gallery(f))
        total = len(store.photos(f))
        if total > 1 and st.button(f"看全部 {total} 張", key="album"):
            album(f)
    st.html(ui.summary(f))
    left, right = st.container(key="body").columns([1.9, 1], gap="large")
    with right, st.container(key="card"):
        st.html(ui.price_card(f, rating))
        kept = f["id"] in favorites.saved()
        st.button("已收藏，按一下取消" if kept else "收藏這間", key="keep", width="stretch", on_click=favorites.toggle, args=(f["id"], int(f["rent"]), f["title"]))
        st.link_button("到 591 看原始刊登", f["url"], key="source", type="primary", width="stretch")
    with left:
        notice = social_housing.notice(f["social_housing"], f["city"])
        if notice:
            st.html(ui.social(notice))
        with section("price", "這個價錢合理嗎", "把這間的開價，和模型預估的行情範圍比一比。"):
            st.html(ui.ruler(f, rating))
            if rating == predict.LABELS[0]:
                st.caption("低這麼多，有時是資料有誤或另有限制，付訂金前先核對房東身分和房子的權狀。")
            if rating in predict.LABELS:
                st.html(ui.reasons(*explain.price_reasons(bundle, f)))
                st.caption("範圍是用雙北房源的「開價」推算的，不是成交價；約六成同房型的房源會落在範圍內。")
        with section("subsidy", "可以申請租補嗎", "租補就是政府的租金補貼，學生也能申請。"):
            st.html(ui.subsidy_box(subsidy.notice(f)))
        with section("cost", "每個月實際要付多少", "租金以外的錢也算進來。用電量可以改成你自己的。"):
            cost_section(f)
        mates = roommates.read(f)
        if f["kind"] in roommates.SHARED or mates["quotes"]:
            with section("mates", "室友是誰", "從房東寫的內容整理，是刊登當時的情況。"):
                st.html(ui.mates_box(mates))
        with section("risk", "要注意什麼", "從房東寫的內容和 591 欄位找出來的，每一項都附原文。"):
            report = risk_section(f, rating)
        with section("facts", "費用和條件", "房東在 591 填的內容，沒填的會寫「沒寫」。"):
            st.html(ui.facts(f))
        with section("walk", "看房清單", "依這間房的狀況調整過，看房時照著走一圈。"):
            checklist_section(f, report)
            with st.expander("房東寫的原文"):
                st.text(risk.mask(f["description"] or "沒有寫描述"))
    others = similar.find_similar(f, df)
    if len(others):
        near = [store.record(x) for _, x in others.iterrows()]
        with section("near", "附近差不多的", similar.compare(f, others)):
            st.html(ui.similar_rows(near, [similar.differences(f, o) for o in near], here))
    st.html(ui.footer(updated))


def main():
    st.set_page_config("RentWise 租得懂", page_icon=str(ui.ICON_FILE), layout="wide", initial_sidebar_state="collapsed")
    st.html(f"<style>{ui.CSS_FILE.read_text(encoding='utf-8')}</style>")
    st.html(ui.brand())
    if not APP_DB.exists() or not MODEL_FILE.exists():
        st.error("還沒有房源資料。先執行 `uv run python -m rentwise.update`，再重新整理這一頁。")
        return
    changed = APP_DB.stat().st_mtime
    df, bundle = listings(changed), model(MODEL_FILE.stat().st_mtime)
    updated = datetime.fromtimestamp(changed).strftime("%Y/%m/%d %H:%M")
    card_actions(df)
    on_saved = st.query_params.get("page") == "saved"
    here = "" if "id" in st.query_params else st.query_params.get("page", "")
    st.html(ui.nav(len(favorites.saved()), here, params()))
    if "id" in st.query_params:
        text = st.query_params["id"]
        detail_page(df, bundle, int(text) if text.isdecimal() and len(text) < 16 else None, updated)
    elif on_saved:
        saved_page(df, bundle, updated)
    elif here == "market":
        market_page(df, bundle, updated)
    else:
        search_page(df, bundle, updated)


main()
