"""公開版，誰都能開。沒有解密金鑰時顯示虛構房源；本機的正式版請執行根目錄的 app.py。

    uv run streamlit run demo/app.py
"""

import os
import sys
import threading
from pathlib import Path

import streamlit as st

ROOT = Path(__file__).resolve().parent.parent
os.environ["RENTWISE_DEMO"] = "1"        # 要在載入 rentwise 之前設定
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))



def renew():
    """主機更新程式檔時不會重開，記憶體裡還是舊模組，和新的 app.py 對不起來；檔案有變就全部重新載入。"""
    now = {str(x): x.stat().st_mtime_ns for x in (ROOT / "rentwise").glob("*.py")}
    with sys.__dict__.setdefault("_rentwise_lock", threading.Lock()):       # 放在 sys，重跑時才不會不見
        if getattr(sys, "_rentwise_files", None) == now:
            return
        for name in [x for x in sys.modules if x.split(".")[0] == "rentwise"]:
            del sys.modules[name]
        st.cache_resource.clear()       # 舊程式整理的房源沒有新欄位
        st.cache_data.clear()
        sys._rentwise_files = now


renew()
from rentwise import live  # noqa: E402

live.refresh()        # 主機有金鑰就換成真實房源，沒有就維持虛構的
MAIN = ROOT / "app.py"
exec(compile(MAIN.read_text(encoding="utf-8"), str(MAIN), "exec"))      # 每次重跑都要執行，所以不能用 import
