"""大數據課期末第 1 步：試攝影機和表情模型。執行：uv run streamlit run emotion_lab.py

看房試看：先記平常的表情，再看照片，比較差了多少。表情小考：照指示做表情，看模型在你臉上、你的光線下猜對多少。
"""

import streamlit as st

from rentwise import camera, emotion, ui
from rentwise.camera import record
from rentwise.paths import ROOT

TRY, TEST = "看房試看", "表情小考"
ASKED = ["平靜", "開心", "驚訝", "難過"]      # 小考考這四種，其他三種一般人很難照指示做出來
HOLD = 3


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
    if not camera.agreed("我同意，開始試用"):
        return
    left, right = st.columns([2, 1], gap="large")
    with right:
        watch, playing = camera.camera()
    with left:
        mode = st.segmented_control("要試什麼", [TRY, TEST], default=TRY, required=True, label_visibility="collapsed", disabled="until" in st.session_state)
        (quiz if mode == TEST else camera.trial)(watch, playing)


main()
