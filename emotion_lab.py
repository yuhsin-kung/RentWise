"""大數據課期末第 1 步：試攝影機和表情模型。執行：uv run streamlit run emotion_lab.py

看房試看：先記平常的表情，再看照片，比較差了多少。表情小考：照指示做表情，看模型在你臉上、你的光線下猜對多少。
"""

import json
import sqlite3
import time
from contextlib import closing

import av
import cv2
import streamlit as st
from streamlit_webrtc import WebRtcMode, webrtc_streamer

from rentwise import emotion, ui
from rentwise.paths import ROOT

USUAL, SECONDS = "平常", 5          # 平常的表情記幾秒
TRY, TEST = "看房試看", "表情小考"
ASKED = ["平靜", "開心", "驚訝", "難過"]      # 小考考這四種，其他三種一般人很難照指示做出來
HOLD = 3
WORDS = {"start": "開啟攝影機", "stop": "關閉攝影機", "select_device": "換一台攝影機", "device_ask_permission": "請允許瀏覽器使用攝影機", "device_access_denied": "瀏覽器沒有允許使用攝影機",
         "device_not_available": "找不到攝影機", "media_api_not_available": "這個瀏覽器不能用攝影機"}


@st.cache_resource(show_spinner="正在載入表情模型")
def reader():
    return emotion.Reader()


@st.cache_data
def homes():
    """示範版的虛構房源，照片是 Unsplash 的示意圖。"""
    with closing(sqlite3.connect(f"file:{(ROOT / 'demo' / 'demo.db').as_posix()}?mode=ro", uri=True)) as db:
        rows = db.execute("SELECT id, title, district, kind, rent, images FROM listings WHERE images LIKE '%http%' ORDER BY id").fetchall()
    out, seen = [], set()
    for number, title, district, kind, rent, images in rows:
        photo = json.loads(images)[0]
        if photo not in seen:
            seen.add(photo)
            out.append({"id": number, "title": title, "where": f"{district}{kind}", "rent": rent, "photo": photo})
    return out[:8]


def watcher(model, watch):
    """攝影機每來一格就呼叫一次。只在記憶體裡讀，不存檔。"""
    def on_frame(frame):
        image, at = frame.to_ndarray(format="bgr24"), time.monotonic()
        if watch.due(at):
            shares, box = model.read(image)
            watch.add(shares, box, at, time.monotonic() - at)
        if watch.box:
            x, y, w, h = watch.box
            cv2.rectangle(image, (x, y), (x + w, y + h), (244, 237, 220), 2)
        return av.VideoFrame.from_ndarray(cv2.flip(image, 1), format="bgr24")       # 左右翻過來，像照鏡子
    return on_frame


def bars(shares):
    """七種表情的長條，固定順序，才不會一直換位置。"""
    order = ["開心", "平靜", "驚訝", "難過", "生氣", "害怕", "厭惡"]
    value = dict(zip(emotion.LABELS, shares if shares is not None else [0] * 7))
    top = max(value, key=value.get) if shares is not None else None
    return '<dl class="moods">' + "".join(f'<div{" class=top" if k == top else ""}><dt>{k}</dt><dd><i style="width:{value[k] * 100:.0f}%"></i></dd><dd>{f"{value[k] * 100:.0f}%" if shares is not None else "–"}</dd></div>' for k in order) + "</dl>"


def points(value):
    value = round(value)
    return "和平常一樣" if not value else f"比平常{'多' if value > 0 else '少'} {abs(value)} 個百分點"


@st.fragment(run_every=.4)
def live_panel(watch, playing):
    shares = watch.live() if playing else None
    said = "攝影機還沒開" if not playing else "沒看到臉，請坐到畫面中間" if shares is None else f"看起來是{emotion.LABELS[int(shares.argmax())]}"
    st.html(f'<p class="mood">{said}</p>{bars(shares)}')
    # 計時到了就停，並重畫整頁換下一步
    until = st.session_state.get("until")
    if until and playing:
        kept = watch.result(watch.part) if watch.part else None
        done, need = kept["seconds"] if kept else 0, until
        st.progress(min(1.0, done / need), text=f"請保持，已記 {done:.0f} 秒，共 {need} 秒")
        if done >= need:
            watch.stop()
            st.session_state.pop("until")
            st.rerun()


def record(watch, part, seconds):
    watch.start(part)
    st.session_state["until"] = seconds


def move(count, step):
    st.session_state["at"] = (st.session_state.get("at", 0) + step) % count


def trial(watch, playing):
    if watch.result(USUAL) is None or st.session_state.get("until"):
        st.html('<h2>先記下你平常的表情</h2><p>看著螢幕，臉放輕鬆就好。每個人平常的表情不一樣，之後看房的反應會和這個比。</p>')
        st.button("開始記 5 秒", type="primary", disabled=not playing or "until" in st.session_state, on_click=record, args=(watch, USUAL, SECONDS))
        return
    rooms = homes()
    home = rooms[st.session_state.setdefault("at", 0)]
    if playing:
        watch.resume(home["id"])
    else:
        watch.stop()
    st.html(f'<img class="view" src="{ui.e(home["photo"])}" alt="房間照片"><h2>{ui.e(home["where"])}，每月 {ui.number(home["rent"])} 元</h2><p>虛構房源，照片是示意圖。</p>')
    with st.container(horizontal=True):
        st.button("上一間", on_click=move, args=(len(rooms), -1))
        st.button("下一間", type="primary", on_click=move, args=(len(rooms), 1))
        st.button("重記平常表情", on_click=record, args=(watch, USUAL, SECONDS), disabled=not playing)
    seen = [(h, watch.result(h["id"])) for h in rooms if h["id"] != home["id"]]
    lines = "".join(f'<tr><td>{ui.e(h["where"])}</td><td>{r["seconds"]:.0f} 秒</td><td>{points(watch.change(h["id"], USUAL)[emotion.HAPPY])}</td></tr>' for h, r in seen if r and r["seconds"] >= 1)
    if lines:
        st.html(f'<h3>看過的</h3><table class="seen"><tr><th>房源</th><th>看了多久</th><th>開心</th></tr>{lines}</table>')


def quiz(watch, playing):
    if "until" not in st.session_state:
        watch.stop()
    st.html(f"<h2>模型在你臉上準不準</h2><p>按下按鈕後做出那個表情，維持 {HOLD} 秒。結果是這 {HOLD} 秒裡，模型猜對的比例。</p>")
    for name in ASKED:
        got = watch.result(f"小考{name}")
        with st.container(horizontal=True, vertical_alignment="center", key=f"ask_{ASKED.index(name)}"):
            st.button(f"做「{name}」", on_click=record, args=(watch, f"小考{name}", HOLD), disabled=not playing or "until" in st.session_state)
            if got and watch.part != f"小考{name}":
                most = emotion.LABELS[int(got["wins"].argmax())]
                st.html(f'<p>猜對 {got["wins"][emotion.LABELS.index(name)] * 100:.0f}%' + (f"，最常猜成{most}" if most != name else "") + "</p>")


def main():
    st.set_page_config("表情辨識試用", layout="wide")
    st.html(ui.styles() + f'<style>{(ROOT / "assets" / "emotion.css").read_text(encoding="utf-8")}</style>')
    st.html('<h1 class="labtitle">表情辨識試用</h1>')
    if not emotion.ready():
        st.html("<p>還沒有表情模型，請先執行 <code>uv run python -m rentwise.emotion</code>。</p>")
        return
    if not st.session_state.get("agreed"):
        st.html('<div class="ask"><p>接下來會用攝影機讀你的表情。</p><ul><li>畫面只在這台電腦上計算，不存照片和影片，也不上傳。</li><li>只算每種表情的平均比例，關掉這頁就清除。</li><li>隨時可以按「關閉攝影機」停止。</li>'
                "<li>模型讀的是臉看起來的樣子，不代表你真正的心情。</li></ul></div>")
        if st.button("我同意，開始試用", type="primary"):
            st.session_state["agreed"] = True
            st.rerun()
        return
    watch = st.session_state.setdefault("watch", emotion.Watch())
    left, right = st.columns([2, 1], gap="large")
    with right:
        camera = webrtc_streamer("camera", mode=WebRtcMode.SENDRECV, video_frame_callback=watcher(reader(), watch), rtc_configuration={"iceServers": []},      # 只在本機連線，不問外面的伺服器
                                 media_stream_constraints={"video": {"width": 640, "height": 480}, "audio": False}, translations=WORDS, async_processing=True)
        playing = camera.state.playing
        if not playing:             # 中途關掉攝影機，這一段就不記了
            watch.stop()
            st.session_state.pop("until", None)
        live_panel(watch, playing)
    with left:
        mode = st.segmented_control("要試什麼", [TRY, TEST], default=TRY, required=True, label_visibility="collapsed", disabled="until" in st.session_state)
        (quiz if mode == TEST else trial)(watch, playing)


main()
