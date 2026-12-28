"""攝影機看房：試用頁（emotion_lab.py）和後台（rentwise/backstage.py）共用。同意之後才開攝影機，畫面不存檔、不上傳。"""

import json
import sqlite3
import time
from contextlib import closing

import av
import cv2
import streamlit as st
import streamlit_webrtc

from rentwise import emotion, ui
from rentwise.paths import ROOT

USUAL, SECONDS = "平常", 5          # 平常的表情記幾秒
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
    return "和基準相同" if not value else f"比基準{'多' if value > 0 else '少'} {abs(value)} 個百分點"


@st.fragment(run_every=.4)
def live_panel(watch, playing):
    shares = watch.live() if playing else None
    said = "攝影機尚未開啟" if not playing else "目前沒有偵測到臉，請面向螢幕" if shares is None else f"目前分數最高：{emotion.LABELS[int(shares.argmax())]}"
    st.html(f'<p class="mood">{said}</p>{bars(shares)}')
    countdown(watch, playing)


def countdown(watch, playing):
    """計時到了就停，並重畫整頁換下一步。"""
    until = st.session_state.get("until")
    if until and playing:
        kept = watch.result(watch.part) if watch.part else None
        done, need = kept["seconds"] if kept else 0, until
        st.progress(min(1.0, done / need), text=f"請自然看著螢幕，已記錄 {done:.0f} 秒，共 {need} 秒")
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
        st.html('<h2>先記錄 5 秒，作為比較基準</h2><p>請自然看著螢幕，不用刻意微笑。之後看房時的分數會和這段比較。</p>')
        st.button("開始 5 秒記錄", type="primary", disabled=not playing or "until" in st.session_state, on_click=record, args=(watch, USUAL, SECONDS))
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
        st.button("重新記錄基準", on_click=record, args=(watch, USUAL, SECONDS), disabled=not playing)
    seen = [(h, watch.result(h["id"])) for h in rooms if h["id"] != home["id"]]
    lines = "".join(f'<tr><td>{ui.e(h["where"])}</td><td>{r["seconds"]:.0f} 秒</td><td>{points(watch.change(h["id"], USUAL)[emotion.HAPPY])}</td></tr>' for h, r in seen if r and r["seconds"] >= 1)
    if lines:
        st.html(f'<h3>已看過的房源</h3><table class="seen"><tr><th>房源</th><th>觀看時間</th><th>開心類別分數</th></tr>{lines}</table>')


def agreed(start):
    """還沒同意就先問。start 是按鈕上的字。"""
    if st.session_state.get("agreed"):
        return True
    st.html('<div class="ask"><p>接下來會使用攝影機，示範表情模型的分類分數。</p><ul><li>影像由這台電腦處理，不保存照片或影片。</li><li>分數只在這一頁顯示，關閉後就會清除，不列入研究紀錄。</li><li>隨時可以按「關閉攝影機」停止。</li>'
            "<li>模型依臉部外觀分類，不代表你的心情。</li></ul></div>")
    if st.button(start, type="primary"):
        st.session_state["agreed"] = True
        st.rerun()
    return False


def stream(watch, on=None):
    """開攝影機，回傳是不是正在拍。on 是 True 或 False 時由程式決定開關，沒給就由畫面上的按鈕決定。"""
    playing = streamlit_webrtc.webrtc_streamer("camera", mode=streamlit_webrtc.WebRtcMode.SENDRECV, video_frame_callback=watcher(reader(), watch), rtc_configuration={"iceServers": []},      # 只在本機連線，不問外面的伺服器
                                               media_stream_constraints={"video": {"width": 640, "height": 480}, "audio": False}, translations=WORDS, async_processing=True, desired_playing_state=on, media_toggle_controls=on is None).state.playing
    if not playing:             # 中途關掉攝影機，這一段就不記了
        watch.stop()
        st.session_state.pop("until", None)
    return playing


def camera():
    """攝影機畫面和即時表情。回傳 (累加的表情, 是不是正在拍)。"""
    watch = st.session_state.setdefault("watch", emotion.Watch())
    playing = stream(watch)
    live_panel(watch, playing)
    return watch, playing
