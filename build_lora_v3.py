"""v3 数据集：把整卡生成拆成「单效果生成」。

一条样本 = 卡面上下文 + 该效果的文本 → 该效果的 Lua 块（`local e=Effect.CreateEffect(c)` 起，
到 `c:RegisterEffect(e)` 止，不含 initial_effect 外壳）。

只有「文本编号条数 == 脚本效果块数」的卡才切样本，避免张冠李戴。
权重沿用 ygo_cards_standard.db 的 weight（越新越高）。
"""
from __future__ import annotations

import json
import re
import sqlite3
from pathlib import Path

ROOT = Path(__file__).resolve().parent
CARDS = ROOT / "ygo_cards_standard.db"
CORPUS = ROOT / "lua_corpus.db"
REPO = ROOT / "lua" / "repo"
OUT = ROOT / "lora_data" / "effect_v3.jsonl"

_CREATE = re.compile(r"Effect\.CreateEffect")
_REGISTER = re.compile(r"c:RegisterEffect\s*\(")

SYS = (
    "你是游戏王 ygopro 引擎的 Lua 开发者。给你一张卡的整体信息和一个单条效果文本，"
    "只写这一个效果对应的 Lua 效果块：以 local e=Effect.CreateEffect(c) 开始，"
    "到 c:RegisterEffect(e) 结束；不要写 initial_effect 外壳、不要写其他效果、不要写解释。"
    "只用标准 API；效果类型/代码/分类不确定时按最接近的官方写法给。"
)


def kind_of(t: str) -> str:
    if "魔法" in t:
        return "魔法"
    if "陷阱" in t:
        return "陷阱"
    return "怪兽"


def blocks(lua: str) -> list[str]:
    lines = lua.splitlines()
    spans, start = [], None
    for i, ln in enumerate(lines):
        if start is None and _CREATE.search(ln):
            start = i
        elif start is not None and _REGISTER.search(ln):
            spans.append((start, i + 1))
            start = None
    return ["\n".join(lines[s:e]) for s, e in spans]


def main() -> None:
    import header_knn

    cards = sqlite3.connect(CARDS)
    rows = cards.execute(
        "select id, name, type_text, desc_norm, weight from cards "
        "where desc_norm is not null and desc_norm != ''"
    ).fetchall()
    cards.close()

    n_cards = n_skip = 0
    with OUT.open("w", encoding="utf-8") as f:
        for cid, name, ttype, desc, weight in rows:
            lua_path = REPO / f"c{cid}.lua"
            if not lua_path.exists():
                continue
            lua = lua_path.read_text(encoding="utf-8", errors="replace")
            bs = blocks(lua)
            texts = header_knn.split_effects(desc)
            if not bs or not texts or len(bs) != len(texts):
                n_skip += 1
                continue
            kind = kind_of(ttype or "")
            ctx = f"卡名：{name}\n种类：{kind} 卡\n整体效果文本：{desc}\n"
            for i, (b, t) in enumerate(zip(bs, texts), 1):
                user = f"{ctx}\n本效果（第 {i} 条）：{t}\n只输出这一段 Lua："
                f.write(json.dumps({
                    "messages": [
                        {"role": "system", "content": SYS},
                        {"role": "user", "content": user},
                        {"role": "assistant", "content": b},
                    ],
                    "weight": max(1.0, float(weight or 1)),
                    "card_id": cid, "idx": i,
                }, ensure_ascii=False) + "\n")
            n_cards += 1
    print(f"cards used={n_cards} skipped={n_skip} samples={OUT.stat().st_size and sum(1 for _ in OUT.open(encoding='utf-8'))}")


if __name__ == "__main__":
    main()
