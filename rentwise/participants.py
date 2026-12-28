"""真人體驗者的名單：誰是試測、誰是正式，研究資料是否完整。

uv run python -m rentwise.participants                    列出名單
uv run python -m rentwise.participants --pilot R-05       改標為試測，保留全部紀錄
uv run python -m rentwise.participants --formal R-05      改標為正式
"""

import argparse
import sys

from rentwise import findings, insights, marketing, segments, visitor

EMOTION = {"used": "有使用", "flat": "差異太小", "few": "有效資料不足", "none": "沒有記錄"}


def mark(pilot=(), formal=()):
    """改標記，只動 users.pilot。有不存在的代號就全部不改。"""
    with marketing.connect() as db:
        known = {x for (x,) in db.execute("SELECT user_id FROM users WHERE source = ?", (marketing.REAL,))}
        if unknown := [c for c in [*pilot, *formal] if c not in known]:
            raise SystemExit(f"找不到代號：{'、'.join(unknown)}。沒有修改任何紀錄。")
        for codes, value in ((pilot, 1), (formal, 0)):
            db.executemany("UPDATE users SET pilot = ? WHERE user_id = ? AND source = ?", [(value, c, marketing.REAL) for c in codes])


def gaps(code, now, data):
    """這位的研究資料少了什麼。"""
    mine = lambda name: data[name][data[name]["user_id"] == code]
    tests, runs, scores, out = mine("experiments"), mine("recommend_runs"), mine("recommend_scores"), []
    tests = tests[tests["experiment"] == "recommend"]
    if not (now["explored"] or now["toured"] >= findings.TOURED):
        out.append("還沒完成挑戰")
    if now["homes"] < segments.FEWEST_HOMES:
        out.append(f"看過 {now['homes']} 間，未滿 {segments.FEWEST_HOMES} 間")
    if not now["done"]:
        out.append(f"評分未完成（{now['rated']} 間）" if now["rated"] else "還沒評分")
    if len(tests):
        if lost := len(set(tests["listing_id"]) - set(scores["listing_id"])):
            out.append(f"{lost} 間沒有模型分數，不能做離線比較")
        elif runs["at"].max() > tests["at"].min():
            out.append("模型分數晚於評分")
    return out


def people(source):
    """一位一列：代號、同意時間、表情狀態、缺少的資料。"""
    data, out = insights.load(source), []
    when, emotion = data["users"].set_index("user_id")["consent_at"], data["recommend_runs"].drop_duplicates("user_id", keep="last").set_index("user_id")["emotion"]
    for code, now in findings.progress(data).iterrows():
        out.append({"code": code, "at": when[code] or "", "emotion": EMOTION[emotion[code]] if code in emotion else "尚未計算", "gaps": gaps(code, now, data)})
    return out


def main(argv=None):
    ask = argparse.ArgumentParser(description="真人體驗者的名單")
    ask.add_argument("--pilot", nargs="+", metavar="代號", default=[])
    ask.add_argument("--formal", nargs="+", metavar="代號", default=[])
    a = ask.parse_args(argv)
    if both := set(a.pilot) & set(a.formal):
        ask.error(f"{'、'.join(sorted(both))} 不能同時是試測和正式")
    mark(a.pilot, a.formal)
    for name, source in (("正式", marketing.REAL), ("試測，不列入正式研究", marketing.PILOT)):
        lines = people(source)
        print(f"\n{name}：{len(lines)} 位")
        for x in lines:
            print(f"  {x['code']}  {x['at'].replace('T', ' ')}  表情資料：{x['emotion']}  {'、'.join(x['gaps']) or '資料完整'}{'  ← 目前使用中' if x['code'] == visitor.who() else ''}")
    print(f"\n{marketing.FORMAL_FROM} 起新加入的人會自動列為正式。")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main()
