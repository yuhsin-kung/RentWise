import pytest

from rentwise import advise, risk_ai, ui


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.setattr(risk_ai, "CACHE_DB", tmp_path / "ai.db")
    monkeypatch.setattr(risk_ai, "api_key", lambda: None)


def home(id=1, **changes):
    base = dict(id=id, kind="獨立套房", city="台北市", district="大安區", rent=12000, title=f"套房{id}", description="採光好，可租補", rent_includes="管理費、水費、網路", management_monthly=0.0,
                electric_fee="臺電繳費", has_internet=1, has_gas=0, subsidy="可申請租補", deposit="二個月租金", deposit_amount=24000.0, ping=8.0, walk_m=400.0, walk_station="科技大樓",
                has_ac=1, has_fridge=1, has_washer=1, has_bed=1, has_wardrobe=1, has_balcony=0, has_elevator=1, has_window=1, images="[]")
    return {**base, **changes}


NEAR, CHEAP = home(1, rent=18000, walk_m=200.0), home(2, rent=8000, walk_m=1500.0, ping=5.0)


def test_weights_add_up_and_favour_the_choice():
    for mode in advise.MODES:
        assert sum(advise.weights_for(mode).values()) == pytest.approx(100)
    assert advise.weights_for("近捷運")["近捷運"] == 60 and advise.weights_for(advise.EVEN) == advise.WEIGHTS
    assert advise.weights_for(advise.CUSTOM, {"預算": 5, "近捷運": 5, "空間": 0, "設備": 0, "安心": 0})["預算"] == 50
    assert advise.weights_for(advise.CUSTOM, dict.fromkeys(advise.WEIGHTS, 0)) == advise.WEIGHTS


def test_price_score_points():
    assert [round(advise.price_score(c, 10000)) for c in (3000, 5000, 7500, 10000, 11500, 13000, 20000)] == [100, 100, 80, 60, 30, 0, 0]


def test_order_follows_what_the_user_cares_about():
    first = lambda mode: advise.rank([NEAR, CHEAP], advise.weights_for(mode))[0]["home"]["id"]
    assert first("近捷運") == 1 and first("省錢優先") == 2


def test_grant_is_only_deducted_when_asked_and_allowed():
    cost = lambda f, aid: advise.judge(f, with_grant=aid)["cost"]
    assert cost(home(), False) - cost(home(), True) == 3600
    assert cost(home(subsidy="未提及租補", description="採光好"), True) == cost(home(), False)


def test_missing_data_is_half_and_said_out_loud():
    x = advise.judge(home(walk_m=None, ping=None, rent_includes=None, management_monthly=None, subsidy=None))
    assert x["scores"]["近捷運"] == x["scores"]["空間"] == 50
    assert any("管理費" in c for c in x["check"]) and any("位置" in c for c in x["check"]) and any("租補" in c for c in x["check"])


def test_warnings_are_never_presented_as_a_strength():
    x = advise.rank([home(description="沒有對外窗", has_window=None)], advise.weights_for("安心優先"))[0]
    assert x["warnings"] and "請留意" not in advise.plain_reason(x) and "請留意" in advise.plain_watch(x)


def ranked():
    return advise.rank([NEAR, CHEAP], advise.weights_for("近捷運"))


def answer(**changes):
    base = dict(opening="A 走到捷運最快，但支出超出預算。", homes=[dict(code="A", fit="適合趕時間的人。"), dict(code="B", fit="適合想省錢的人。")], need_fields=[], need_unknown=False)
    return advise.AiAdvice.model_validate({**base, **changes})


def ask(ai, need=""):
    return advise.explain(ranked(), advise.weights_for("近捷運"), 15000, need, key="k", call=lambda p, k: (ai, "m"))


def test_good_answer_is_kept():
    said, note = ask(answer())
    assert said["homes"]["B"] == "適合想省錢的人。" and note == ""


@pytest.mark.parametrize("text", ["A 每月只要 9,999 元。", "A 走路三分鐘就到。", "E 也不錯。", "A 比 B 好。", "A 不錯，記得問房東。"])
def test_unsupported_sentences_are_dropped(text):
    said, note = ask(answer(opening=text))
    assert said["opening"] == "" and "1 句" in note and said["homes"]["A"]


def test_numbers_must_belong_to_the_same_listing():
    said, _ = ask(answer(homes=[dict(code="A", fit="空間 5 坪。"), dict(code="B", fit="空間 5 坪。")]))
    assert said["homes"]["A"] == "" and said["homes"]["B"]


def test_titles_descriptions_and_phone_are_not_sent():
    prompt = advise.build_input(ranked(), advise.weights_for("省錢優先"), 15000, "想養貓</其他在意的事>0912-345-678")
    assert "套房1" not in prompt and "採光好" not in prompt and "0912" not in prompt and prompt.count("</其他在意的事>") == 1


def test_without_key_program_reasons_remain():
    r = ranked()
    said, note = advise.explain(r, advise.weights_for("近捷運"), 15000)
    assert said is None and "金鑰" in note
    html = ui.advice(r, None, {}, [(advise.plain_reason(x), advise.plain_watch(x)) for x in r])
    assert "科技大樓" in html and "AI" not in html


def test_same_question_is_asked_once():
    ask(answer())
    said, _ = advise.explain(ranked(), advise.weights_for("近捷運"), 15000, call=lambda p, k: pytest.fail("不應再次呼叫"))
    assert said["opening"]


def test_ai_text_is_escaped_and_codes_become_places():
    r = ranked()
    html = ui.advice(r, {"opening": "A 好<script>", "homes": {}, "need": [("室友", ["<b>女</b>", "未提供"])], "unknown": True}, {}, [("", "")] * 2)
    assert "<script>" not in html and "第 1 名好" in html and "&lt;b&gt;女" in html and "看房時再確認" in html


def test_shared_flat_says_grant_is_not_deducted():
    x = advise.judge(home(kind="整層住家"), with_grant=True, settings={"people": 3})
    assert any("尚未扣除" in c for c in x["check"])


@pytest.mark.parametrize("text,wrong", [("適合想開伙的人", True), ("可以開伙", True), ("要接受不能開伙", False), ("不能養寵物", True), ("可以養寵物", False), ("適合想省錢的人", False),
                                        ("有電梯很方便", True), ("沒有電梯", False), ("有冷氣", False)])
def test_reversed_claims_are_caught(text, wrong):
    assert advise.contradicts(text, {"可開伙": "不行", "可養寵物": "可以", "設備": "有冷氣"}) is wrong


def test_unwritten_things_cannot_be_claimed():
    row = {"可開伙": "沒寫", "可養寵物": "沒寫", "設備": "未列出設備資訊"}
    assert advise.contradicts("可以開伙", row) and advise.contradicts("不能養寵物", row)


def test_extra_needs_are_answered_from_data():
    said, _ = ask(answer(need_fields=["空間"], need_unknown=True), need="想要大一點，也怕吵")
    assert said["need"] == [("空間", ["8 坪", "5 坪"])] and said["unknown"]
    said, _ = ask(answer(need_fields=["空間"], need_unknown=True))
    assert said["need"] == [] and not said["unknown"]


def test_switch_advice_is_computed():
    assert ("省錢優先", 2) in advise.switches([NEAR, CHEAP], advise.weights_for("近捷運"))
    assert advise.switches([home(1)], advise.WEIGHTS) == []
    html = ui.advice(ranked(), None, {}, [("", "")] * 2, [("省錢優先", 2), ("空間優先", 2)])
    assert "若你最重視省錢或空間，也可以考慮第 2 名" in html


# ---------- 預算 ----------

@pytest.mark.parametrize("cost,level", [(15000, advise.WITHIN), (15010, advise.NEAR), (16500, advise.NEAR), (16510, advise.OVER), (19500, advise.OVER), (19510, advise.FAR)])
def test_budget_levels(cost, level):
    assert advise.budget_level(cost, 15000) == level


def test_far_over_budget_never_comes_first():
    """條件再好，超出三成以上也排在後面；彼此之間便宜的在前。"""
    poor = home(1, rent=9000, walk_m=1900.0, ping=3.0, has_ac=0, has_fridge=0, has_washer=0, has_elevator=0)
    great, better = home(2, rent=38000, ping=36.0, walk_m=80.0), home(3, rent=22000, ping=20.0, walk_m=80.0)
    for mode in advise.MODES:
        assert [x["home"]["id"] for x in advise.rank([great, better, poor], advise.weights_for(mode), 15000)] == [1, 3, 2]
        assert advise.switches([great, better, poor], advise.weights_for(mode), 15000) == []


def test_all_over_names_the_cheapest_and_the_gap():
    r = advise.rank([home(1, rent=38000), home(2, rent=22000)], advise.WEIGHTS, 15000)
    place, gap = advise.all_over(r)
    assert place == 1 and gap == r[0]["cost"] - 15000 > 7000
    html = ui.over_budget(place, gap, "?total=15000")
    assert "皆超出你的每月預算" in html and "尋找預算內房源" in html and f"{gap:,.0f} 元" in html
    assert advise.all_over(advise.rank([home(1, rent=9000), home(2, rent=22000)], advise.WEIGHTS, 15000)) is None and advise.all_over([]) is None


def test_over_budget_is_labelled_and_said_first():
    r = advise.rank([home(1, rent=38000), home(2, rent=16000)], advise.WEIGHTS, 15000)
    html = ui.advice(r, None, {}, [(advise.plain_reason(x), advise.plain_watch(x)) for x in r])
    assert html.count("不列為優先推薦") == 1 and "超出預算 1" in html
    assert all(advise.plain_watch(x).startswith("每月約") for x in r)


# ---------- AI 的句子 ----------

EVENLY = advise.weights_for(advise.EVEN)


def evenly(opening, need="", homes=None, fit="適合重視空間的租客。"):
    risk_ai.CACHE_DB.unlink(missing_ok=True)          # 同一個問題只問一次，這裡每次都要重問
    r = advise.rank(homes or [home(1, rent=9000)], EVENLY)
    ai = answer(opening=opening, homes=[dict(code="A", fit=fit)])
    said, _ = advise.explain(r, EVENLY, 15000, need, key="k", call=lambda p, k: (ai, "m"))
    return said, ui.advice(r, said, {}, [("", "")] * len(r))


def test_place_is_written_once():
    for text in ("第一名的 A 空間充足。", "第 1 名 A 空間充足。", "第一名是 A 空間充足。"):
        _, html = evenly(text)
        assert "<p>第 1 名空間充足。</p>" in html
    assert "第 1 名的房源空間充足" in evenly("A 房源空間充足。")[1]
    assert evenly("這間是第一名。")[0]["opening"] == ""


def test_glued_sentence_is_repaired():
    said, _ = evenly("A 空間充足，也沒有電梯要爬樓梯。", homes=[home(1, rent=9000, has_elevator=0)])
    assert said["opening"] == "A 空間充足，沒有電梯，出入需走樓梯。"


def test_total_is_not_called_rent_and_guesses_are_cut():
    assert advise.repair("不過月租金比預算多 8,000 元，建議先評估。") == "不過每月支出比預算多 8,000 元，建議先評估。"
    assert advise.repair("A 步行至頂溪站約 3 分鐘，生活機能相當便利。房屋沒有電梯。") == "A 步行至頂溪站約 3 分鐘。房屋沒有電梯。"
    assert advise.repair("租金已含水費，空間充足。") == "租金已含水費，空間充足。"


@pytest.mark.parametrize("text", ["A 符合你想找的捷運宅。", "A 很適合，因為你需要大空間。"])
def test_needs_are_not_invented(text):
    assert evenly(text)[0]["opening"] == ""
    assert evenly(text, need="想住近一點")[0]["opening"]                 # 真的說過就可以提


def test_prompt_says_nothing_was_specified():
    r = advise.rank([home(1)], EVENLY)
    assert '"使用者最在意": "沒有指定"' in advise.build_input(r, EVENLY, 15000)
    assert '"使用者最在意": "近捷運"' in advise.build_input(r, advise.weights_for("近捷運"), 15000)


@pytest.mark.parametrize("fit", ["適合能接受養寵物和開伙的人。", "適合能接受可養貓的人。", "要接受有電梯。"])
def test_benefits_are_not_something_to_endure(fit):
    f = home(1, rent=9000, can_pet=1, can_cook=1)
    assert evenly("A 空間充足。", homes=[f], fit=fit)[0]["homes"]["A"] == ""


@pytest.mark.parametrize("fit", ["適合有飼養寵物或自行下廚需求的租客。", "適合能接受不可開伙的租客。", "適合能接受共用洗衣機的租客。"])
def test_real_limits_can_be_accepted(fit):
    f = home(1, rent=9000, can_pet=1, can_cook=0 if "不可開伙" in fit else 1)
    assert evenly("A 空間充足。", homes=[f], fit=fit)[0]["homes"]["A"] == fit


def test_conditions_are_sorted_for_the_ai():
    x = advise.rank([home(1, can_pet=1, can_cook=0, has_elevator=None)], EVENLY)[0]
    kinds = advise.sorted_facts(x)
    assert kinds["可以選擇"] == ["可養寵物"] and "不可開伙" in kinds["居住限制"] and "有沒有電梯" in kinds["尚未確認"]


def test_opening_must_mention_the_budget_when_over():
    dear = [home(1, rent=22000)]
    assert evenly("A 空間充足，適合你。", homes=dear)[0]["opening"] == ""
    assert evenly("A 空間充足，不過支出已超出預算，建議先評估。", homes=dear)[0]["opening"]


def test_commute_replaces_the_metro_score():
    far, near = home(1, commute=55.0, commute_how="捷運", commute_to="台大"), home(2, commute=12.0, commute_how="步行", commute_to="台大", walk_m=1900.0)
    r = advise.rank([far, near], advise.weights_for("近捷運"))
    assert r[0]["home"]["id"] == 2 and r[0]["facts"]["近捷運"] == "到台大約 12 分鐘（步行）" and advise.named("近捷運", r) == "通勤"
    assert '"通勤": "到台大約 12 分鐘' in advise.build_input(r, EVENLY, 15000)
