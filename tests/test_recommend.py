"""全站推薦：快速算法的結果要和逐間細算完全相同。"""

import pytest

from rentwise import advise, paths, predict, recommend, store
from rentwise.social_housing import CONFIRMED

DEMO_DB, DEMO_MODEL = paths.ROOT / "demo" / "demo.db", paths.ROOT / "demo" / "rent_model.joblib"


@pytest.fixture(scope="module")
def pool():
    return recommend.eligible(store.load(DEMO_DB), predict.load_model(DEMO_MODEL)["bands"])


@pytest.mark.parametrize("mode", [m for m in advise.MODES if m != advise.CUSTOM])
@pytest.mark.parametrize("aid", [False, True])
def test_shortcut_gives_the_same_scores_as_checking_everything(pool, mode, aid):
    weights, found = advise.weights_for(mode), pool[store.match(pool, total=14000, aid=aid)]
    slow = advise.rank([store.record(x) for _, x in found.iterrows()], weights, 14000, aid)
    quick = recommend.top(found, weights, 14000, aid)
    assert [x["total"] for x in quick] == [x["total"] for x in slow[:recommend.SHOWN]]


def test_everything_recommended_is_within_budget(pool):
    out = recommend.top(pool[store.match(pool, total=12000)], advise.WEIGHTS, 12000)
    assert len(out) == recommend.SHOWN and all(x["level"] == advise.WITHIN for x in out)


def test_unsuitable_homes_are_left_out():
    df = store.load(DEMO_DB)
    kept = recommend.eligible(df, predict.load_model(DEMO_MODEL)["bands"])
    assert len(kept) < len(df) and not (kept["social_housing"] == CONFIRMED).any() and not kept["after_subsidy"].any()


def test_same_building_and_price_is_listed_once(pool):
    import pandas as pd
    one = pool[store.match(pool, total=12000)].head(1)
    twins = pd.concat([one, one.assign(id=1), one.assign(id=2)], ignore_index=True)
    assert len(recommend.top(twins, advise.WEIGHTS, 12000)) == 1


def test_nothing_found_is_an_empty_list(pool):
    assert recommend.top(pool.iloc[:0], advise.WEIGHTS, 5000) == []
