"""從攝影機畫面讀表情。全部在這台電腦上計算，畫面讀完就丟，只留下每種表情的平均比例。

臉部偵測用 OpenCV 的 YuNet，表情分類用 OpenCV Zoo 的 MobileFaceNet（七種表情，官方公布在 RAF-DB 上的準確率是 88.27%）。
模型猜的是「臉看起來像哪種表情」，不等於真正的心情，所以看房時比較的是和自己平常表情的差別。

第一次使用要下載模型：uv run python -m rentwise.emotion
"""

import hashlib
import threading
import time

import cv2
import numpy as np
import requests

from rentwise.paths import MODEL_DIR

FOLDER = MODEL_DIR / "face"
SOURCE = "https://huggingface.co/opencv/"
FILES = {     # 檔名：(網址, SHA-256)。內容對不上就不用
    "face.onnx": (SOURCE + "face_detection_yunet/resolve/main/face_detection_yunet_2023mar.onnx", "8f2383e4dd3cfbb4553ea8718107fc0423210dc964f9f4280604804ed2552fa4"),
    "expression.onnx": (SOURCE + "facial_expression_recognition/resolve/main/facial_expression_recognition_mobilefacenet_2022july.onnx", "4f61307602fc089ce20488a31d4e4614e3c9753a7d6c41578c854858b183e1a9")}
LABELS = ["生氣", "厭惡", "害怕", "開心", "平靜", "難過", "驚訝"]        # 順序是模型輸出的順序
HAPPY, CALM = LABELS.index("開心"), LABELS.index("平靜")
EYES_NOSE_MOUTH = np.array([[38.2946, 51.6963], [73.5318, 51.5014], [56.0252, 71.7366], [41.5493, 92.3655], [70.7299, 92.2041]], np.float32)     # 模型訓練時五官所在的位置
SIZE = 112
WIDE = 480              # 找臉前先縮到這個寬度，比較快
SURE = .75              # 多確定才算是臉
SMALLEST = 40           # 臉太小（縮圖後的像素）就讀不準，當成沒看到


def ready():
    return all((FOLDER / name).exists() for name in FILES)


def fetch():
    """下載還沒有的模型，先核對內容再存檔。"""
    FOLDER.mkdir(parents=True, exist_ok=True)
    for name, (url, digest) in FILES.items():
        if (FOLDER / name).exists():
            continue
        reply = requests.get(url, timeout=60)
        reply.raise_for_status()
        if hashlib.sha256(reply.content).hexdigest() != digest:
            raise ValueError(f"{name} 的內容和預期不同，沒有存檔")
        (FOLDER / name).write_bytes(reply.content)


def softmax(values):
    values = np.exp(values - values.max())
    return values / values.sum()


class Reader:
    """找出畫面裡最大的一張臉，讀出七種表情各占多少。同一個 Reader 不能同時給兩個執行緒用，所以上鎖。"""

    def __init__(self):
        # 專案路徑有中文，OpenCV 直接開檔會失敗，所以先讀進記憶體
        data = {name: np.fromfile(FOLDER / name, np.uint8) for name in FILES}
        self.faces = cv2.FaceDetectorYN.create("onnx", data["face.onnx"], np.empty(0, np.uint8), (WIDE, WIDE), SURE)
        self.net = cv2.dnn.readNetFromONNX(data["expression.onnx"])
        self.lock = threading.Lock()

    def read(self, image):
        """回傳 (七種表情的比例, 臉的位置 x, y, 寬, 高)；沒看到臉就是 (None, None)。"""
        scale = WIDE / image.shape[1]
        small = cv2.resize(image, (WIDE, max(1, round(image.shape[0] * scale))))
        with self.lock:
            self.faces.setInputSize((small.shape[1], small.shape[0]))
            found = self.faces.detect(small)[1]
            if found is None:
                return None, None
            face = max(found, key=lambda f: f[2] * f[3])
            if min(face[2:4]) < SMALLEST:
                return None, None
            turn, _ = cv2.estimateAffinePartial2D(face[4:14].reshape(5, 2) / scale, EYES_NOSE_MOUTH, method=cv2.LMEDS)
            if turn is None:
                return None, None
            straight = cv2.warpAffine(image, turn, (SIZE, SIZE))
            self.net.setInput(cv2.dnn.blobFromImage(straight, 1 / 127.5, (SIZE, SIZE), (127.5,) * 3, swapRB=True))
            return softmax(self.net.forward().ravel()), tuple(int(v / scale) for v in face[:4])


class Watch:
    """把一段時間的讀數累加起來。只存總和與次數，不存畫面，也不存每一刻的讀數。

    攝影機的執行緒呼叫 add，畫面的執行緒呼叫其他的。part 是現在在記什麼，例如「平常」或某一間房源；None 時只更新即時數字。
    """
    EVERY = .15         # 幾秒讀一次。表情不會變那麼快，每一格都算只是浪費
    GAP = .5            # 兩次讀數隔太久（例如離開座位），中間不算有在看
    LOST = 1.5          # 多久沒看到臉就顯示找不到

    def __init__(self):
        self.lock = threading.Lock()
        self.part, self.sums, self.now = None, {}, None
        self.last_try = self.last_seen = float("-inf")
        self.box, self.cost = None, None

    def due(self, at):
        with self.lock:
            if at - self.last_try < self.EVERY:
                return False
            self.last_try = at
            return True

    def start(self, part):
        """開始記這一段，之前同名的重來。"""
        with self.lock:
            self.part = part
            self.sums[part] = {"total": np.zeros(len(LABELS)), "wins": np.zeros(len(LABELS), int), "reads": 0, "seconds": 0.0}

    def resume(self, part):
        """接著記這一段，保留之前的，例如回頭再看同一間。"""
        with self.lock:
            self.part = part
        if part not in self.sums:
            self.start(part)

    def stop(self):
        with self.lock:
            self.part = None

    def add(self, shares, box=None, at=None, cost=None):
        at = time.monotonic() if at is None else at
        with self.lock:
            self.box = box
            if shares is None:
                return
            gap = at - self.last_seen
            self.last_seen, self.cost = at, cost
            # 即時數字取一點平均，才不會一直跳
            self.now = shares if self.now is None or gap > self.LOST else .6 * self.now + .4 * shares
            if self.part is not None:
                kept = self.sums[self.part]
                kept["total"] = kept["total"] + shares
                kept["wins"][int(np.argmax(shares))] += 1
                kept["reads"] += 1
                kept["seconds"] += gap if gap <= self.GAP else 0

    def live(self, at=None):
        """現在的比例；一陣子沒看到臉就是 None。"""
        at = time.monotonic() if at is None else at
        with self.lock:
            return None if self.now is None or at - self.last_seen > self.LOST else self.now.copy()

    def result(self, part):
        """這一段的平均。沒有讀到臉就是 None。"""
        with self.lock:
            kept = self.sums.get(part)
            if not kept or not kept["reads"]:
                return None
            return {"shares": kept["total"] / kept["reads"], "wins": kept["wins"] / kept["reads"], "reads": kept["reads"], "seconds": kept["seconds"]}

    def change(self, part, base):
        """這一段比平常多或少幾個百分點。"""
        a, b = self.result(part), self.result(base)
        return None if a is None or b is None else (a["shares"] - b["shares"]) * 100


if __name__ == "__main__":
    fetch()
    print("表情模型已準備好：", FOLDER)
