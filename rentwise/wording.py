"""從標題和描述的用字估計「比同區同房型同坪數貴或便宜多少」，當成租金模型的一個特徵。

- 數字一律換成 0，描述裡寫的租金、電話不會變成線索。
- 用雜湊而不是字彙表，模型檔裡不會留下任何描述原文。
"""

import re

import numpy as np
import pandas as pd
from sklearn.feature_extraction.text import HashingVectorizer, TfidfTransformer
from sklearn.linear_model import Ridge
from sklearn.model_selection import GroupKFold

COLUMN = "text_clue"
SIZE = 2 ** 17
LENGTH = 1500        # 描述再長也只看前面，後面多半是仲介的罐頭介紹
KINDS = ["整層住家", "獨立套房", "分租套房"]


def plain(df):
    text = lambda c: df[c].fillna("").astype(str) if c in df else pd.Series("", df.index)
    return [re.sub(r"\d+", "0", s)[:LENGTH] for s in text("title") + " " + text("description")]


def count_words(df):
    return HashingVectorizer(analyzer="char", ngram_range=(2, 3), n_features=SIZE, alternate_sign=False, norm=None,
                             dtype=np.float32).transform(plain(df))


def basics(df, districts):
    """坪數、房型和行政區；文字只負責解釋這些以外的差別。"""
    ping = np.log(pd.to_numeric(df["ping"], errors="coerce").clip(2, 200)).fillna(2.0)
    out = {"ping": ping, "ping2": ping ** 2}
    for k in KINDS:
        out[k] = (df["kind"] == k).astype(float)
        out[f"{k}_ping"] = out[k] * ping
    for d in districts:
        out[f"dist_{d}"] = (df["district"] == d).astype(float)
    return pd.DataFrame(out).to_numpy()


class Wording:
    def __init__(self, districts):
        self.districts = list(districts)

    def fit(self, df, rent, words=None):
        words = count_words(df) if words is None else words
        base, log = basics(df, self.districts), np.log(rent)
        rest = log - Ridge(1.0).fit(base, log).predict(base)
        self.weights = TfidfTransformer(sublinear_tf=True).fit(words)
        self.model = Ridge(3.0, solver="sparse_cg", tol=1e-3).fit(self.weights.transform(words), rest)
        return self

    def predict(self, df, words=None):
        return self.model.predict(self.weights.transform(count_words(df) if words is None else words))


def unseen(df, rent, groups, districts, words, folds=4):
    """訓練資料自己的線索：每一筆都由沒看過同一間、同一棟的文字模型估，否則會偷看答案。"""
    out = np.zeros(len(df))
    for a, b in GroupKFold(folds).split(df, groups=groups):
        out[b] = Wording(districts).fit(df.iloc[a], rent[a], words[a]).predict(None, words[b])
    return out
