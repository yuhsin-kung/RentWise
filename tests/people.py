"""造幾位假的真人體驗者，只給測試用。每人看房模式六間、推薦評九間（沒開攝影機的六間）。"""
import json

import numpy as np

from rentwise import marketing
from rentwise.marketing import REAL


def add(count=8, no_camera=1, seed=3, homes=None):
    rng, out = np.random.default_rng(seed), []
    homes = homes or [1000 + i for i in range(60)]
    with marketing.connect() as db:
        for i in range(count):
            code, at, camera = f"R-{i + 1:02d}", f"2026-12-26T1{i % 8}:00:00", i >= no_camera
            marketing.add(db, "users", [{"user_id": code, "source": REAL, "created_at": at, "consent_at": at}])
            session = db.execute("INSERT INTO sessions (user_id, started_at, ended_at) VALUES (?, ?, ?)", (code, at, at)).lastrowid
            same = {"session_id": session, "user_id": code, "at": at}
            marketing.add(db, "events", [{**same, "action": "click", "listing_id": n, "rent": 12000} for n in homes[:5 + i % 4]])
            mood = lambda happy, stage, n=None: {**same, "listing_id": n, "stage": stage, "seconds": 5, "reads": 20, "angry": 0, "disgust": 0, "fear": 0, "happy": happy, "calm": 1 - happy, "sad": 0, "surprise": 0}
            if camera:
                marketing.add(db, "emotion_logs", [mood(.1, "usual")])
            for j in range(6):
                n, band, bright = homes[10 + j], ("high", "near", "low")[j % 3], j < 3
                start = int(rng.integers(3, 5))
                scores = [start, max(1, start - (j % 3 == 0)), min(5, max(1, start + (-2, 0, 1)[j % 3]))]
                detail = json.dumps({"rent": 12000, "gap": 0, "band": band, "looks": ["採光好"] * bright + ["陽台"] * (j % 2)}, ensure_ascii=False)
                marketing.add(db, "experiments", [{**same, "experiment": "price", "arm": arm, "position": j + 1, "listing_id": n, "liking": v, "would_save": int(v >= 4) if arm == "fair_rent" else None, "detail": detail} for arm, v in zip(("photo", "rent", "fair_rent"), scores)])
                if camera:
                    marketing.add(db, "emotion_logs", [mood(float(np.clip(.1 + .3 * bright + rng.normal(0, .08), 0, 1)), "photo", n)])
            arms = "ABC" if camera else "AB"
            order = rng.permutation(len(arms) * 3)
            detail = json.dumps({"of": len(order), "looks": []})
            marketing.add(db, "experiments", [{**same, "experiment": "recommend", "arm": arms[k // 3], "position": int(p) + 1, "listing_id": homes[20 + k], "liking": int(np.clip(rng.integers(2, 5) + (k >= 3), 1, 5)), "would_save": int(rng.random() < .4), "detail": detail} for k, p in enumerate(order)])
            out.append(code)
    return out
