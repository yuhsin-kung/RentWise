"""AI 數據洞察：送出去什麼、哪些句子不顯示、用不了的時候圖表還在不在。"""

import json

import pytest

from rentwise import backstage, frame, paths, reader, risk_ai
from rentwise.marketing import SIMULATED
from tests.test_backstage import built, ready, text, visit  # noqa: F401

GIVEN = [["homes", "符合的套房有 4,202 間，加上條件後剩 68 間。"], [SIMULATED, "「甲群」有 64% 的搜尋不到 12 間。"], [SIMULATED, "「乙群」有 29% 的搜尋不到 12 間。"], [SIMULATED, "三群的占比：「甲群」40%、「乙群」35%、「丙群」25%。"]]


def ok(words, facts, part="found", page="groups"):
    return reader.fine(reader.Line(text=words, facts=facts), GIVEN, part, page)


def test_good_sentences_are_kept():
    assert ok("套房從 4,202 間減少到 68 間。", [1]) and ok("模擬結果中，甲群有 64% 的搜尋不到 12 間，乙群為 29%。", [2, 3])
    assert ok("可以考慮先協助甲群。", [2], "meaning") and ok("還需要真人使用者的搜尋紀錄。", [1], "need")


@pytest.mark.parametrize("words, facts", [
    ("套房剩 70 間。", [1]), ("套房剩 68%。", [1]), ("套房剩六十八間。", [1]), ("套房剩不到一成。", [1]),          # 數字、單位不對，或沒辦法核對
    ("套房剩 68 間。", []), ("套房剩 68 間。", [9]), ("套房剩 68 間。", [2]),                                    # 沒有依據，或依據不是那一筆
    ("模擬結果中，甲群有 29% 的搜尋不到 12 間。", [2, 3]), ("模擬結果中，有一群 64% 的搜尋不到 12 間。", [2]), ("模擬結果中，甲群占 35%。", [4]),   # 寫成別群的數字
    ("甲群有 64% 的搜尋不到 12 間。", [2]), ("模擬中，甲群的租客有 64% 的搜尋不到 12 間。", [2]),                  # 把模擬寫成真實租客
    ("因為電梯太少，剩 68 間。", [1]), ("多數條件只剩 68 間。", [1]), ("模擬中，乙群多半已經流失。", [3]), ("房東可以買廣告。", [1]), ("「丁群」剩 68 間。", [1]), ("", [1])])
def test_unsupported_sentences_are_dropped(words, facts):
    assert not ok(words, facts)


def test_meaning_must_stay_a_suggestion():
    assert not ok("找房健檢提升了甲群的體驗。", [2], "meaning") and not ok("可以先建議甲群放寬寵物條件。", [2], "meaning")
    assert not ok("還需要收集更多模擬使用者的資料。", [2], "need") and not ok("可以先用找房健檢協助甲群。", [2], "meaning", "trial")


def test_shares_of_some_searches_are_not_written_as_all():
    given = [["homes", "在適用的 328 種條件中，「不限電梯」能讓 82% 達到 12 間。"]]
    say = lambda words: reader.fine(reader.Line(text=words, facts=[1]), given, "found")
    assert say("在適用的條件中，不限電梯能讓 82% 達到 12 間。") and not say("不限電梯能讓 82% 達到 12 間。")


PEOPLE_SHARE = [SIMULATED, "在納入分群的 1,845 位模擬使用者中，29% 屬於「甲群」、27% 屬於「乙群」。", reader.of("人", ("29%", ["納入分群"], False), ("27%", ["納入分群"], False))]
SEARCH_SHARE = ["mixed", "「甲群」族群的模擬搜尋中，只看基本條件時 40% 不到 12 間，加上偏好後為 47%。", reader.of("搜尋", ("40%", ["只看"], True), ("47%", ["加上"], True))]
ACTIVE_SHARE = ["mixed", "最近 7 天內仍在看房並有搜尋紀錄的 525 位模擬使用者中，230 位（44%）至少一半的搜尋不到 12 間。", reader.of("人", ("44%", ["仍在看房"], False))]
LOST = [SIMULATED, "從「加入比較」到「前往 591」減少 334 人。"]


@pytest.mark.parametrize("fact, words, good", [
    (PEOPLE_SHARE, "在納入分群的 1,845 位模擬使用者中，27% 屬於「乙群」族群。", True),
    (PEOPLE_SHARE, "在納入分群的 1,845 位模擬使用者中，29% 屬於「甲群」、27% 屬於「乙群」。", True),
    (PEOPLE_SHARE, "在模擬搜尋中，「乙群」占 27%。", False),                                               # 實際出現過：使用者占比寫成搜尋占比
    (PEOPLE_SHARE, "在模擬搜尋中，1,845 位模擬使用者分成幾群，其中「乙群」占 27%。", False),
    (PEOPLE_SHARE, "模擬使用者中，27% 屬於「乙群」。", False),                                               # 沒寫出只算納入分群的人
    (PEOPLE_SHARE, "在納入分群的 1,845 位模擬使用者中，29% 屬於「乙群」。", False),
    (SEARCH_SHARE, "「甲群」族群的模擬搜尋中，只看基本條件時 40% 不到 12 間，加上偏好後為 47%。", True),
    (SEARCH_SHARE, "模擬結果中，40% 的模擬使用者屬於「甲群」。", False),
    (SEARCH_SHARE, "在模擬使用者中，「甲群」只看基本條件時 40% 不到 12 間。", False),
    (SEARCH_SHARE, "「甲群」族群的模擬搜尋中，只看基本條件時 47% 不到 12 間，加上偏好後為 40%。", False),     # 前後寫反
    (ACTIVE_SHARE, "最近 7 天內仍在看房並有搜尋紀錄的模擬使用者中，44% 至少一半的搜尋不到 12 間。", True),
    (ACTIVE_SHARE, "模擬使用者中，44% 至少一半的搜尋不到 12 間。", False),
    (ACTIVE_SHARE, "最近 7 天內仍在看房的人，模擬搜尋中有 44% 不到 12 間。", False),
    (ACTIVE_SHARE, "最近7天內仍在看房的525位模擬使用者中，有44%至少一半的搜尋不到12間。", True),                # 沒空格也看得懂
    (LOST, "模擬使用者從「加入比較」到「前往 591」減少 334 人。", True),
    (LOST, "在模擬搜尋中，從「加入比較」到「前往 591」減少 334 人。", False)])
def test_who_is_counted_must_be_right(fact, words, good):
    assert reader.fine(reader.Line(text=words, facts=[1]), [fact], "found", "groups") is good


@pytest.mark.parametrize("words, good", [
    ("本研究事先設定，符合分析條件的參與者達 20 位時，才計算並呈現 95% 信賴區間，可以避免太早下結論。", True),
    ("租得懂的樣本需要累積滿 20 位真人，才可以計算出 95% 區間。", False),                                    # 實際出現過：把研究門檻寫成統計限制
    ("本研究事先設定，必須達 20 位才能計算 95% 區間。", False), ("可以等達 20 位再看結果。", False)])
def test_our_own_threshold_is_not_a_law(words, good):
    given = [[SIMULATED, "本研究事先設定，符合分析條件的真人參與者達 20 位時才計算並呈現 95% 信賴區間。"]]
    assert reader.fine(reader.Line(text=words, facts=[1]), given, "meaning", "trial") is good


def test_old_or_wrong_answers_are_not_shown_again(tmp_path, monkeypatch):
    monkeypatch.setattr(paths, "INSIGHTS_FILE", tmp_path / "i.json")
    right, wrong = ["在納入分群的 1,845 位模擬使用者中，27% 屬於「乙群」族群。", [1]], ["在模擬搜尋中，「乙群」占 27%。", [1]]

    def saved(found, **more):
        kept = {"version": reader.PROMPT_VERSION, "facts": [PEOPLE_SHARE], "out": {"found": found, "meaning": [], "need": []}, "dropped": 0, "turn": 1, "at": "2026-12-28T17:00"} | more
        paths.INSIGHTS_FILE.write_text(json.dumps({"groups": kept}, ensure_ascii=False), encoding="utf-8")
        return reader.last("groups")
    assert saved([right, wrong])["out"]["found"] == [right] and saved([right, wrong])["dropped"] == 1
    assert saved([wrong]) is None and saved([right], version="reader-8") is None


def test_spacing_follows_the_site():
    assert reader.tidy("有26%佔2,000位") == "有 26% 占 2,000 位" and reader.tidy("近 30 天") == "近 30 天"


def answer(page_given):
    """照抄第一筆數據，一定通過檢查；另外加一句錯的。"""
    first = page_given[0][1].split("。")[0].replace("「", "").replace("」", "")
    good = reader.Line(text=("模擬結果：" if page_given[0][0] != "homes" else "") + first[:80], facts=[1])
    return reader.AiReading(found=[good, reader.Line(text="剩 987654 間。", facts=[1])], meaning=[reader.Line(text="可以考慮先測試。", facts=[1])], need=[reader.Line(text="還需要真人使用者的資料。", facts=[1])])


@pytest.fixture
def gemini(tmp_path, monkeypatch):
    monkeypatch.setattr(risk_ai, "CACHE_DB", tmp_path / "ai.db")
    monkeypatch.setattr(risk_ai, "api_key", lambda: "test")
    sent = []

    def call(prompt, key, **more):
        sent.append(prompt)
        line = next(x for x in prompt.splitlines() if x.startswith("1."))
        kind = next(k for k, name in reader.KINDS.items() if f"［{name}］" in line)
        return answer([[kind, line.split("］", 1)[1]]]), "fake"
    monkeypatch.setattr(risk_ai, "call_gemini", call)
    return sent


@pytest.fixture
def drawn(monkeypatch):
    """記下畫了哪些圖表。"""
    seen, real = [], frame.charts
    monkeypatch.setattr(frame, "charts", lambda name, data, *a, **k: (seen.append(name), real(name, data, *a, **k))[1])
    return seen


@pytest.mark.parametrize("name", ["overview", "groups", "value", "conditions"])
def test_asks_only_when_pressed_and_keeps_it(ready, gemini, name):  # noqa: F811
    at = visit(name)
    assert "AI 數據洞察" in text(at) and "名詞說明" in text(at) and gemini == []
    at.button(key="insight_make").click().run()
    said = text(at)
    assert not at.exception and len(gemini) == 1 and all(x in said for x in reader.PARTS.values()) and "987654" not in said and "另有 1 句" in said
    again = visit(name)
    assert "查看依據的數據" in text(again) and len(gemini) == 1                      # 再打開是存好的
    again.button(key="insight_make").click().run()
    assert len(gemini) == 2 and "第 2 次解讀" in gemini[1]
    assert not any(x in gemini[0] for x in ("R-0", "user_id", "真人研究"))


@pytest.mark.parametrize("name, chart", [("overview", "overview"), ("groups", "groups"), ("value", "activity"), ("conditions", "conditions")])
def test_charts_survive_when_gemini_is_down(ready, gemini, drawn, monkeypatch, name, chart):  # noqa: F811
    def down(*a, **k):
        raise risk_ai.AiUnavailable("Gemini 目前忙碌中，請稍後再試。")
    monkeypatch.setattr(risk_ai, "call_gemini", down)
    at = visit(name)
    drawn.clear()
    at.button(key="insight_make").click().run()
    assert not at.exception and "圖表和分析不受影響" in at.warning[0].value and drawn == [chart] and not paths.INSIGHTS_FILE.exists()


def test_failure_keeps_the_last_answer(ready, gemini, monkeypatch):  # noqa: F811
    at = visit("conditions")
    at.button(key="insight_make").click().run()
    monkeypatch.setattr(risk_ai, "api_key", lambda: None)
    at.button(key="insight_make").click().run()
    assert at.warning and "可以考慮先測試。" in text(at) and reader.last("conditions")


def test_broken_file_and_missing_numbers_do_not_break_the_page(ready, gemini, monkeypatch):  # noqa: F811
    for bad in ("{", "[]", '{"conditions": {"out": 1}}'):
        paths.INSIGHTS_FILE.write_text(bad, encoding="utf-8")
        assert "產生 AI 洞察" in [b.label for b in visit("conditions").button]
    monkeypatch.setitem(reader.FACTS, "conditions", lambda data: data["沒有這一項"])
    assert "目前的數據不足以整理成洞察" in text(visit("conditions"))


def test_old_answers_say_the_data_has_changed(ready, gemini):  # noqa: F811
    at = visit("conditions")
    at.button(key="insight_make").click().run()
    kept = json.loads(paths.INSIGHTS_FILE.read_text(encoding="utf-8"))
    kept["conditions"]["facts"][-1][1] = "以前的數據"
    paths.INSIGHTS_FILE.write_text(json.dumps(kept), encoding="utf-8")
    again = visit("conditions")
    assert "之後數據已更新" in text(again)


def test_missing_parts_are_asked_once_more(tmp_path, monkeypatch):
    monkeypatch.setattr(paths, "INSIGHTS_FILE", tmp_path / "i.json")
    monkeypatch.setattr(risk_ai, "CACHE_DB", tmp_path / "ai.db")
    line, asked = lambda words: reader.Line(text=words, facts=[1]), []

    def call(prompt, key):
        asked.append(prompt)
        return reader.AiReading(found=[line("套房剩 68 間。")], meaning=[line("可以先提示。" if len(asked) == answer_at else "已經有效。")], need=[line("需要真人紀錄。")]), "fake"
    answer_at = 2
    assert reader.ask("conditions", GIVEN, "k", call) == "" and len(asked) == 2 and reader.last("conditions")["out"]["meaning"]
    asked.clear()
    answer_at = 9
    assert reader.ask("groups", GIVEN, "k", call) == "" and len(asked) == 2 and reader.last("groups")["out"]["meaning"] == []      # 還是缺，就照實說這部分沒有


# ---------- 真人研究 ----------

@pytest.mark.parametrize("name", ["overview", "groups", "value"])
def test_real_people_are_never_sent(ready, gemini, name):  # noqa: F811
    at = visit(name, source="真人")
    assert "insight_make" not in [b.key for b in at.button] and gemini == []


def test_real_study_is_read_by_rules(ready, gemini):  # noqa: F811
    at = visit("trial")
    assert "暫不提出結論。目前 0 位" in text(at) and "不會傳送給 Gemini" in text(at) and "insight_make" not in [b.key for b in at.button]


def gap(n, state, mean):
    return {"gap": {"n": n, "state": state, "mean": mean}}


def test_rules_follow_the_numbers():
    base = {"few": 5, "goal": 20}
    said = reader.by_rule(base | {"effect": gap(12, "early", .4), "extra": gap(3, "few", 0)})
    assert "高 0.40 分" in said["found"][0] and "初步觀察" in said["found"][0] and "只有 3 位" in said["found"][1] and "維持現狀" in said["meaning"][0]
    said = reader.by_rule(base | {"effect": gap(22, "up", .5), "extra": gap(21, "down", -.3)})
    assert "低 0.30 分" in said["found"][1] and "不建議採用" in said["meaning"][0] and len(said["need"]) == 1
    assert "維持不使用表情" in reader.by_rule(base | {"effect": gap(22, "up", .5), "extra": gap(21, "flat", 0)})["meaning"][0]


def test_every_page_has_its_words():
    assert set(reader.FACTS) == set(reader.SCOPE) == set(backstage.TERMS)


@pytest.mark.parametrize("words, good", [
    ("租得懂適合先測試提供房源比較的功能來協助下一步。", False), ("租得懂可以考慮新增找房健檢功能。", False),
    ("租得懂可以考慮在房源比較之後，提示下一步可以聯絡看房。", True), ("租得懂可以考慮提供找房健檢的功能說明。", True)])
def test_existing_features_are_not_suggested_again(words, good):
    from rentwise.marketing import SIMULATED
    assert reader.fine(reader.Line(text=words, facts=[1]), [[SIMULATED, "模擬使用者減少最多的步驟是比較。"]], "meaning", "overview") is good


@pytest.mark.parametrize("name, said", [("overview", "近 30 天、全部使用者"), ("conditions", "範例條件和固定試算")])
def test_fixed_scope_is_written_under_the_title(ready, gemini, name, said):  # noqa: F811
    html = text(visit(name))
    assert html.index("AI 數據洞察</h2>") < html.index("不會隨上方篩選條件變動") < html.index("查看傳送給 Gemini 的內容") and said in html
