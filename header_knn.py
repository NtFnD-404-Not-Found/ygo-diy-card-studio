"""从 2.7 万条真实效果里学「效果文本 → (SetType, SetCode)」的映射。

做法是最朴素的 kNN：把每条效果文本切成字符 3-gram，用倒排索引找相似效果，
取相似度最高的 k 条投票。评估用留一法（排除自己），不接触参考脚本的其余部分。

用法：
    python header_knn.py --eval 500          # 评估
    python header_knn.py --text "..."        # 预测单条
"""
from __future__ import annotations

import argparse
import math
import random
import re
import sqlite3
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent
CORPUS = ROOT / "lua_corpus.db"
CARDS = ROOT / "ygo_cards_standard.db"

NUM_RE = re.compile(r"^\s*(?:[①②③④⑤⑥⑦⑧⑨⑩]|\d+[.、)）])\s*[：:]?\s*")


MARK = "①②③④⑤⑥⑦⑧⑨⑩"
CREDIT_RE = re.compile(
    r"^(?:[—\-]{2,}\s*DIY|DIY\s*[:：]|DIY\s+by\b|LUA\s*by\b|lua\s*by\b"
    r"|DoItYourself|Do\s*It\s*Yourself|Script\s*by|作者|译\s*[:：])", re.I)
# 署名行常出现在行中（「——DoItYourselfby千鸢彩花」「--Luaby零衣」「版权所属：520乐土」）
CREDIT_SUB = re.compile(
    r"(?:DoItYourself|Do\s*It\s*Yourself|Script\s*by|版权所属|MidJourney"
    r"|作者\s*[:：]|Lua\s*by)", re.I)


def split_effects(desc: str) -> list[str]:
    """按「行首编号」切效果；行内引用（如「这个卡名的①②的效果」）不算分界。

    总述句（「这个卡名的①②效果…」「此卡名的卡1回合仅可发动1张」）属效果外文本，
    不算独立效果。MD 文本常把编号写在行中间（「…。②：…」），先统一挪到行首再切。
    """
    if not desc:
        return []
    text = "\n".join(ln for ln in desc.replace("\r", "").split("\n")
                      if not CREDIT_RE.match(ln.strip()) and not CREDIT_SUB.search(ln))
    # 「。②：」「；②：」这类行内编号 → 换行
    text = re.sub(r"(?<=[。；;])\s*(?=[" + MARK + "])", "\n", text)
    text = re.sub(r"(?m)^[ \t]*(?=[" + MARK + "])", "\n", text)
    parts = text.split("\n")
    if len(parts) == 1:  # 还是没切开：退回到原文兜底
        parts = [text]
    out: list[str] = []
    for p in parts:
        t = NUM_RE.sub("", p.strip())
        t = re.sub(r"\s+", "", t)
        if len(t) < 8:
            continue
        if CREDIT_RE.match(t) or CREDIT_SUB.search(t):
            continue
        # 总述句/发动条件句不是独立效果
        if re.match(r"^(?:这个卡名|这张卡名|此卡名)", t):
            continue
        # 融合/同调/超量素材行（「「同框」怪兽＋灵摆怪兽」「4星怪兽×2」）不是效果
        if re.search(r"[＋+]|[×xX]\s*\d", t) and not re.search(r"[：:。，,；;]", t):
            continue
        # 灵摆刻度行「←9【灵摆】9→」也不是效果
        if re.match(r"^[←→\s]*\d+\s*【灵摆】", t):
            continue
        out.append(t)
    return out


def grams(text: str, n: int = 3) -> Counter:
    t = re.sub(r"\s+", "", text)
    return Counter(t[i:i + n] for i in range(max(0, len(t) - n + 1)))


def load_pairs() -> list[dict]:
    cards = sqlite3.connect(CARDS)
    rows = cards.execute(
        "select id, desc_norm, type_text from cards where desc_norm is not null"
    ).fetchall()
    cards.close()
    desc = {r[0]: (r[1], r[2] or "") for r in rows}
    corp = sqlite3.connect(CORPUS)
    rows = corp.execute(
        "select card_id, idx, type, code from effects order by card_id, idx"
    ).fetchall()
    corp.close()

    def kind_of(t: str) -> str:
        if "魔法" in t:
            return "spell"
        if "陷阱" in t:
            return "trap"
        return "monster"

    by_card: dict[int, list] = defaultdict(list)
    for cid, idx, etype, code in rows:
        by_card[cid].append((idx, etype, code))

    pairs = []
    for cid, effs in by_card.items():
        if cid not in desc:
            continue
        text, ttype = desc[cid]
        lines = split_effects(text)
        if len(lines) != len(effs):
            continue
        for (idx, etype, code), line in zip(effs, lines):
            if not etype:
                continue
            pairs.append({"cid": cid, "idx": idx, "text": line, "kind": kind_of(ttype),
                          "type": etype, "code": code or ""})
    return pairs


class Knn:
    def __init__(self, pairs: list[dict]):
        self.pairs = pairs
        self.post: dict[str, list[int]] = defaultdict(list)
        for i, p in enumerate(pairs):
            seen = set()
            for g in grams(p["text"]):
                if g in seen:
                    continue
                seen.add(g)
                self.post[g].append(i)
        n = len(pairs)
        self.idf = {g: math.log(1 + n / len(ids)) for g, ids in self.post.items()}

    def predict(self, text: str, kind: str, k: int = 15, exclude: int | None = None) -> tuple[str, str]:
        gs = grams(text)
        score: dict[int, float] = defaultdict(float)
        for g, cnt in gs.items():
            w = self.idf.get(g, 0.0)
            for i in self.post.get(g, ()):
                if self.pairs[i]["kind"] != kind:
                    continue
                score[i] += w
        ranked = sorted(score.items(), key=lambda x: x[1], reverse=True)
        votes: Counter = Counter()
        for i, w in ranked:
            if i == exclude:
                continue
            p = self.pairs[i]
            votes[(p["type"], p["code"])] += w
            if sum(1 for _ in votes) >= k * 4:
                break
        if not votes:
            return "", ""
        (t, c), _ = votes.most_common(1)[0]
        return t, c


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--eval", type=int, default=0)
    ap.add_argument("--seed", type=int, default=11)
    ap.add_argument("--k", type=int, default=15)
    ap.add_argument("--text", default=None)
    ap.add_argument("--kind", default="monster", choices=["monster", "spell", "trap"])
    args = ap.parse_args()

    pairs = load_pairs()
    print(f"训练对：{len(pairs)} 条", flush=True)
    knn = Knn(pairs)

    if args.text:
        print(knn.predict(args.text, args.kind, k=args.k))
        return

    random.Random(args.seed).shuffle(pairs)
    sample = pairs[: args.eval or 300]
    t_ok = c_ok = both = 0
    miss = Counter()
    for p in sample:
        t, c = knn.predict(p["text"], p["kind"], k=args.k)
        t_ok += t == p["type"]
        c_ok += c == p["code"]
        both += (t, c) == (p["type"], p["code"])
        if (t, c) != (p["type"], p["code"]):
            miss[(p["type"], t, p["code"], c)] += 1
    n = len(sample)
    print(f"样本 {n}  type {t_ok/n:.1%}  code {c_ok/n:.1%}  完全一致 {both/n:.1%}")
    for (rt, gt, rc, gc), v in miss.most_common(6):
        print(f"  {v:4d}  真实 {rt}/{rc}  →  预测 {gt}/{gc}")


if __name__ == "__main__":
    main()
