import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CRAWL_DB = ROOT / "rentwise" / "rentwise.db"      # 爬蟲寫入的原始資料，其他程式只讀
MOI_DIR = ROOT / "租屋資料" / "內政部實價登錄" / "原始檔"
APP_DB = ROOT / "data" / "app.db"                 # 清洗後、給 App 用的資料
FAVORITES_DB = ROOT / "data" / "favorites.db"      # 使用者的收藏，不會被更新覆蓋
MODEL_DIR = ROOT / "models"
MODEL_FILE = MODEL_DIR / "rent_model.joblib"
REPORT_FILE = MODEL_DIR / "report.json"
OSM_FILE = ROOT / "data" / "osm" / "taiwan-latest.osm.pbf"   # 只有重建步行路網時需要
WALK_FILE = ROOT / "data" / "walk_network.npz"
DISTRICTS_FILE = ROOT / "assets" / "map" / "districts.json"
OPENDATA_DIR = ROOT / "data" / "opendata"          # 臺北市資料大平臺下載的原始檔
MARKETING_DB = ROOT / "data" / "marketing.db"      # 消費者行為（大數據課期末）；模擬和真人用 users.source 分開
CLUSTERS_FILE = ROOT / "data" / "clusters.json"    # K-Means 選群數的過程和各群平均
REHEARSAL_FILE = ROOT / "data" / "rehearsal.json"  # 推薦研究的模擬演練，不是研究結果
INSIGHTS_FILE = ROOT / "data" / "insights.json"    # Gemini 寫過的洞察，連同當時的數據
VISITOR_FILE = ROOT / "data" / "visitor.json"      # 現在的體驗者和同意狀態

# 公開版（demo/app.py）：收藏存在訪客自己的瀏覽器，AI 有次數限制
DEMO = os.environ.get("RENTWISE_DEMO") == "1"
FAKE = DEMO             # 目前顯示的是虛構房源；rentwise/live.py 拿到真實房源後會改成 False
if DEMO:
    APP_DB, MODEL_FILE = ROOT / "demo" / "demo.db", ROOT / "demo" / "rent_model.joblib"
