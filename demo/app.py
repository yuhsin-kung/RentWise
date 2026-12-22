"""公開版，誰都能開。沒有解密金鑰時顯示虛構房源；本機的正式版請執行根目錄的 app.py。

    uv run streamlit run demo/app.py
"""

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
os.environ["RENTWISE_DEMO"] = "1"        # 要在載入 rentwise 之前設定
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from rentwise import live  # noqa: E402

live.refresh()        # 主機有金鑰就換成真實房源，沒有就維持虛構的
MAIN = ROOT / "app.py"
exec(compile(MAIN.read_text(encoding="utf-8"), str(MAIN), "exec"))      # 每次重跑都要執行，所以不能用 import
