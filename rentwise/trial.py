"""真人體驗的三步流程和推薦評分。三種推薦方式怎麼挑，見 suggest.py。

評分時不說哪一間是怎麼挑的，免得影響評分；全部評完才公布。
"""

import streamlit as st

from rentwise import favorites, findings, marketing, paths, segments, store, study, suggest, tour, ui, visitor
from rentwise.findings import NAMES, TOURED
from rentwise.walk import SPEED


def bar(count, label, page):
    with st.container(key="tour_bar", horizontal=True, vertical_alignment="center", horizontal_alignment="right"):
        st.html(f"<p>{count}</p>", width="content")
        st.button(label, key="trial_out", on_click=study.go, args=(page,))


def mine():
    """(這位的進度, 全部紀錄)。"""
    kept = visitor.records()
    return findings.progress(kept).iloc[0], kept


def played(now):
    """第一步做完了沒。之前用看房模式做過的也算。"""
    return bool(now["explored"]) or now["toured"] >= TOURED


def wishes():
    """自己設定的條件：最近一次在「你有多懂租？」填的，沒玩過就用租屋偏好。三種推薦都先用它篩。"""
    likes, needs = visitor.likes(), visitor.explored()
    if not needs:
        return likes
    says = needs["says"]
    return {**likes, "budget": needs["budget"], "kinds": [needs["kind"]], "districts": needs["districts"], "max_walk_m": 10 * SPEED if "walk" in says else None, "needs": [x for k, x in (("lift", "電梯"), ("balc", "陽台")) if k in says]}


def joined():
    """沒參加或暫停記錄時說明原因，回傳能不能繼續。"""
    if visitor.on():
        return True
    paused = visitor.status() == visitor.PAUSED
    st.html(f'<h1 class="page">體驗流程</h1><p>{"你已暫停記錄，恢復記錄後才能繼續體驗。" if paused else "體驗會記下你的操作和評分，所以要先參加研究。"}</p>')
    if paused:
        st.button("繼續記錄", key="again", on_click=visitor.resume)
    elif st.button("查看參加說明", key="join"):
        study.consent()
    return False


# ---------- 體驗流程 ----------

def flow():
    bar("", "回到找房", "")
    if not joined():
        return
    now, _ = mine()
    done = [played(now), now["homes"] >= segments.FEWEST_HOMES, bool(now["done"])]
    said = [f"完成，{'有' if now['camera'] else '沒'}開鏡頭", f"完成，看了 {now['homes']} 間", "完成"]
    left = ["", f"目前看了 {now['homes']} 間" if now["homes"] else "", f"目前評了 {now['rated']} 間" if now["rated"] else ""]
    steps = [("你有多懂租？", "猜 6 間房的租金，再做 6 題二選一，最後取得你的租屋偏好報告。可以開鏡頭，也可以不開。", "開始挑戰", "explore"),
             ("照平常的方式找房", f"從報告的條件開始找，點開房源，喜歡的就收藏。看滿 {segments.FEWEST_HOMES} 間就可以往下。", "去找房", ""),
             ("評推薦給你的房源", "用不同方式挑出來的，最多 9 間，順序打散。看完再告訴你哪間是怎麼挑的。", "接著評分" if now["rated"] else "開始評分", "rate")]
    current = done.index(False) if False in done else None
    with st.container(key="flow"):
        st.html(f'<h1>{"三步都完成了，謝謝你" if current is None else "三步完成體驗"}</h1><p>代號 {visitor.who()}。照自己的步調來，中途離開也會記得做到哪裡。</p>')
        for i, (name, text, label, page) in enumerate(steps):
            with st.container(key=f"flow_{'now' if i == current else 'step'}_{i}", horizontal=True, vertical_alignment="center", horizontal_alignment="distribute"):
                st.html(f'<h2>{name}</h2><p class="soft">{text}{f"<br>{left[i]}。" if i == current and left[i] else ""}</p>', width="stretch")
                if i == current:
                    st.button(label, key="flow_go", type="primary", on_click=study.go, args=(page,))
                elif done[i]:
                    st.html(f'<p class="state">{said[i]}</p>', width="content")
        if current is None:
            st.button("看推薦結果", key="flow_result", type="primary", on_click=study.go, args=("rate",))


# ---------- 推薦評分 ----------

def plan(df, everything, kept):
    """要評的名單。第一次進來時從現在還有的房源（df）選好存起來，之後都用同一份。"""
    known = set(everything["id"])
    if not (chosen := visitor.plan()):
        with st.spinner("正在挑選房源"):
            group = suggest.nearest_group(kept, marketing.homes()) if paths.MARKETING_DB.exists() else None
            arms = suggest.pick(df, wishes(), kept, visitor.seen(), group)
        chosen = {"arms": arms, "homes": suggest.shuffled(arms)}
        visitor.save_plan(**chosen)
    return chosen | {"open": [n for n in chosen["homes"] if n in known]}


def keep(chosen, home, liking_key, save_key):
    """存這一間的評分。"""
    number, picked = int(home["id"]), st.session_state.get(liking_key)
    if not picked:
        return
    save = bool(st.session_state.get(save_key))
    arms = [k for k, part in chosen["arms"].items() if number in part]
    visitor.recommended(chosen["homes"].index(number) + 1, number, 5 - study.FACES.index(picked), save, arms, suggest.detail(home, of=len(chosen["open"])))
    if save and number not in favorites.saved():
        favorites.toggle(number, home["rent"], home["title"])


def facts(f):
    gap = round((f["rent"] / f["predicted_rent"] - 1) * 100)
    lines = [f"比 AI 預估的中間值{'高' if gap > 0 else '低'} {abs(gap)}%" if gap else "和 AI 預估的中間值差不多", f"{ui.ping_text(f.get('ping'))}・{ui.floor_text(f)}", ui.walk_text(f) if f.get("walk_m") else "附近沒有捷運站",
             "可申請租補" if f.get("can_subsidy") == 1 else "租補：刊登內容未提及"]
    return '<ul class="facts2">' + "".join(f"<li>{ui.e(x)}</li>" for x in lines) + "</ul>"


def rate(df, everything):
    if not visitor.on():
        bar("", "回到找房", "")
        joined()
        return
    now, kept = mine()
    if now["homes"] < segments.FEWEST_HOMES or not played(now):          # 前兩步沒做完，推薦沒有依據
        flow()
        return
    chosen = plan(df, everything, kept)
    tests = kept["experiments"][kept["experiments"]["experiment"] == "recommend"]
    left = [n for n in chosen["open"] if n not in set(tests["listing_id"])]
    if not left:
        results(chosen, tests, everything)
        return
    f, total = store.record(everything[everything["id"] == left[0]].iloc[0]), len(chosen["open"])
    bar(f"第 {total - len(left) + 1} 間，共 {total} 間", "先停在這裡", "try")
    photos, ask = st.container(key="tour").columns([2.3, 1], gap="large")
    with photos:
        tour.photos(f)
    liking_key, save_key = f"like_pick_{f['id']}", f"trial_save_{f['id']}"
    with ask, st.container(key="tour_ask"):
        st.html(f'<h2>{ui.e(f["district"])}{ui.e(f["kind"])}</h2><p class="rent">{ui.number(f["rent"])}<small>元／月</small></p>{facts(f)}')
        picked = study.faces("想租這種房子嗎？", f"pick_{f['id']}")
        st.checkbox("我想收藏這間", key=save_key)
        st.button("看結果" if len(left) == 1 else "看下一間", key="trial_next", type="primary", width="stretch", disabled=picked is None, on_click=keep, args=(chosen, f, liking_key, save_key))


# ---------- 結果 ----------

def headline(scores):
    """scores：{方式: 平均分}"""
    best = [k for k, v in scores.items() if abs(v - max(scores.values())) < 1e-9]
    if len(best) == len(scores):
        return "幾種方式挑的，你一樣喜歡"
    return "、".join(f"「{NAMES[k][0]}」" for k in best) + "挑的，你最喜歡"


def results(chosen, tests, everything):
    bar("", "回到找房", "")
    given = dict(zip(tests["listing_id"], tests["liking"]))
    arms = {k: [n for n in part if n in given] for k, part in sorted(chosen["arms"].items())}
    scores = {k: sum(given[n] for n in part) / len(part) for k, part in arms.items() if part}
    with st.container(key="tour_done"):
        if not scores:
            st.html("<h1>沒有可以推薦的房源了</h1><p>房源都看過，或已經下架。</p>")
        else:
            rows = ""
            for k in scores:
                cells = ""
                for n in arms[k]:
                    home = everything[everything["id"] == n]
                    f = store.record(home.iloc[0]) if len(home) else None
                    photo = f'<img src="{ui.e((store.photos(f, "400x300") or [""])[0])}" alt="">' if f else ""
                    cells += f'<div>{photo}<span>{ui.e(f["district"]) + " " + ui.number(f["rent"]) + " 元" if f else "已經下架"}<br><b>{study.FACES[5 - int(given[n])]}</b></span></div>'
                rows += f'<div class="way{" best" if scores[k] == max(scores.values()) else ""}"><div><h2>{NAMES[k][0]}</h2><p class="soft">{NAMES[k][1].replace("他", "你")}</p></div><div class="three">{cells}</div><p class="score"><b>{scores[k]:.1f}</b> 分</p></div>'
            missing = "" if "C" in chosen["arms"] else "沒有足夠的表情資料，所以只比前兩種。"
            same = "同一間被兩種方式選到時只評一次，兩邊都算。" if len(chosen["homes"]) < sum(map(len, chosen["arms"].values())) else ""
            st.html(f'<h1>{headline(scores)}</h1><p>滿分 5 分，是你給的評分平均。</p><div class="ways">{rows}</div><p class="soft">只有 {len(given)} 間，換一批結果可能不同。{same}{missing}</p>')
        with st.container(key="tour_after", horizontal=True):
            st.button("換下一位體驗", key="trial_swap", on_click=study.change_person)
            st.button("看我的紀錄", key="trial_mine", on_click=study.go, args=("mine",))
