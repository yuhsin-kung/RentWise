"""表情辨識：累加的算法、下載核對，以及模型真的讀得到臉。"""

from types import SimpleNamespace

import numpy as np
import pytest
import streamlit_webrtc
from streamlit.testing.v1 import AppTest

from rentwise import emotion
from rentwise.paths import ROOT

needs_model = pytest.mark.skipif(not emotion.ready(), reason="還沒下載表情模型")


def only(name, share=1.0):
    out = np.full(7, (1 - share) / 6)
    out[emotion.LABELS.index(name)] = share
    return out


def test_watch_averages_and_compares_with_usual():
    w = emotion.Watch()
    w.start("平常")
    for i in range(4):
        w.add(only("平靜"), at=i * .2)
    w.start(1)
    w.add(only("開心"), at=.8)
    w.add(only("平靜"), at=1.0)
    got = w.result(1)
    assert got["reads"] == 2 and got["shares"][emotion.HAPPY] == .5 and got["wins"][emotion.CALM] == .5
    assert w.result("平常")["seconds"] == pytest.approx(.6)
    assert w.change(1, "平常")[emotion.HAPPY] == pytest.approx(50)


def test_time_away_is_not_counted():
    w = emotion.Watch()
    w.start(1)
    w.add(only("平靜"), at=0)
    w.add(None, at=.2)
    w.add(only("平靜"), at=30)
    assert w.result(1)["seconds"] == 0 and w.result(1)["reads"] == 2


def test_live_expires_and_nothing_is_kept_when_stopped():
    w = emotion.Watch()
    w.add(only("開心"), at=0)
    assert w.live(at=1) is not None and w.live(at=5) is None
    assert w.result(1) is None and w.change(1, "平常") is None
    w.start(1)
    w.stop()
    w.add(only("開心"), at=.1)
    assert w.result(1) is None


def test_resume_keeps_and_start_clears():
    w = emotion.Watch()
    w.resume(1)
    w.add(only("開心"), at=0)
    w.resume(1)
    assert w.result(1)["reads"] == 1
    w.start(1)
    assert w.result(1) is None


def test_reads_are_spaced():
    w = emotion.Watch()
    assert w.due(1.0) and not w.due(1.05) and w.due(1.2)


def test_only_totals_are_kept():
    """說好只留統計：不管看多久，留下來的東西一樣多。"""
    w = emotion.Watch()
    w.start(1)
    for i in range(500):
        w.add(only("開心"), (1, 2, 3, 4), at=i * .1)
    assert w.sums[1]["total"].shape == (7,) and set(w.sums[1]) == {"total", "wins", "reads", "seconds"}


def test_wrong_download_is_refused(tmp_path, monkeypatch):
    class Reply:
        content = b"not a model"
        raise_for_status = staticmethod(lambda: None)
    monkeypatch.setattr(emotion, "FOLDER", tmp_path / "face")
    monkeypatch.setattr(emotion.requests, "get", lambda *a, **k: Reply)
    with pytest.raises(ValueError):
        emotion.fetch()
    assert not emotion.ready() and not list((tmp_path / "face").iterdir())


@needs_model
def test_blank_picture_has_no_face():
    assert emotion.Reader().read(np.full((480, 640, 3), 128, np.uint8)) == (None, None)


@pytest.fixture
def camera(monkeypatch):
    """假的攝影機：AppTest 沒有真的瀏覽器連線。"""
    state = SimpleNamespace(playing=False)
    monkeypatch.setattr(streamlit_webrtc, "webrtc_streamer", lambda *a, **k: SimpleNamespace(state=state))
    return state


def button(page, label):
    return next(b for b in page.button if b.label == label)


def text(page):
    return " ".join(h.proto.body for h in page.get("html"))


@needs_model
def test_page_flow(camera):
    page = AppTest.from_file(str(ROOT / "emotion_lab.py"), default_timeout=60).run()
    assert not page.exception and [b.label for b in page.button] == ["我同意，開始試用"]
    page.button[0].click().run()
    assert not page.exception and button(page, "開始 5 秒記錄").disabled        # 攝影機還沒開，不能記

    camera.playing = True
    page.run()
    button(page, "開始 5 秒記錄").click().run()
    watch = page.session_state["watch"]
    assert watch.part == "平常"
    for i in range(30):
        watch.add(only("平靜"), at=i * .2)
    page.run()
    assert not page.exception and "until" not in page.session_state
    first = watch.part
    assert first not in (None, "平常")           # 自動接到第一間
    for i in range(20):
        watch.add(only("開心"), at=100 + i * .2)
    button(page, "下一間").click().run()
    assert not page.exception and watch.part != first
    assert "比基準多 100 個百分點" in text(page)

    camera.playing = False
    page.run()
    assert not page.exception and watch.part is None        # 關掉攝影機就不再記


@needs_model
def test_quiz_scores_and_names_the_mistake(camera):
    camera.playing = True
    page = AppTest.from_file(str(ROOT / "emotion_lab.py"), default_timeout=60)
    page.session_state["agreed"] = True
    page.run()
    page.segmented_control[0].set_value("表情小考").run()
    button(page, "做「難過」").click().run()
    watch = page.session_state["watch"]
    for i in range(20):
        watch.add(only("平靜"), at=i * .2)
    page.run()
    assert not page.exception and "猜對 0%，最常猜成平靜" in text(page)
