"""构造 LoRA 训练数据（只用官方卡，不含 520/DIY 包）。

  A. lua      ：卡名/种类/中文效果/日文原文 → 真实脚本（lua/repo/c<id>.lua）
  B. zh_style ：日文原文 → 官方中文（zh-CN，不是官方简中 zh-SC）

权重：w = 100 * 0.5 ** (距发售月数 / 24)，参考日 2026-12-03（与 ygo_cards_standard.db 一致）。
输出：lora_data/lua.jsonl、lora_data/zh_style.jsonl
"""
from __future__ import annotations

import json
import sqlite3
from pathlib import Path

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "lora_data"
SCRIPTS = ROOT / "lua" / "repo"
JA_CDB = ROOT / "refs" / "ja-JP-cards.cdb"

SYS_LUA = (
    "你是游戏王卡片脚本生成器。根据卡名、卡种与效果文本写出 ygopro 可用的 Lua 脚本。"
    "严格遵循该卡的真实写法：函数命名、SetType、SetCode、Category 与 Duel 调用都用语料里"
    "最常见的写法，不要引入同义替代或自创封装。"
)
SYS_ZH = "你是游戏王卡片文本译者。把日文效果文本译成官方中文（zh-CN 风格），保留 ①②③ 编号与全部术语。"


def main() -> None:
    OUT.mkdir(exist_ok=True)
    std = sqlite3.connect(ROOT / "ygo_cards_standard.db")
    rows = std.execute(
        "select id, name, type_text, desc_norm, weight from cards"
    ).fetchall()
    std.close()

    ja_con = sqlite3.connect(JA_CDB)
    ja = {cid: (desc or "").strip() for cid, desc in ja_con.execute("select id, desc from texts")}
    ja_con.close()

    a, b = [], []
    for cid, name, typ, zh, w in rows:
        weight = float(w or 40)
        ja_text = ja.get(cid, "")
        p = SCRIPTS / f"c{cid}.lua"
        if p.exists():
            lua = p.read_text(encoding="utf-8", errors="replace")
            a.append({
                "id": cid, "weight": weight,
                "messages": [
                    {"role": "system", "content": SYS_LUA},
                    {"role": "user", "content":
                        f"卡名：{name}\n种类：{typ}\n中文效果：{zh}\n日文原文：{ja_text}\n输出 Lua："},
                    {"role": "assistant", "content": lua},
                ],
            })
        if ja_text and zh:
            b.append({
                "id": cid, "weight": weight,
                "messages": [
                    {"role": "system", "content": SYS_ZH},
                    {"role": "user", "content": ja_text},
                    {"role": "assistant", "content": zh},
                ],
            })

    def dump(path: Path, items: list[dict]) -> None:
        with path.open("w", encoding="utf-8") as fh:
            for it in items:
                fh.write(json.dumps(it, ensure_ascii=False) + "\n")

    dump(OUT / "lua.jsonl", a)
    dump(OUT / "zh_style.jsonl", b)
    wavg = sum(x["weight"] for x in a) / max(len(a), 1)
    print(f"lua 样本 {len(a)} 条（平均权重 {wavg:.1f}），zh_style 样本 {len(b)} 条")
    print("来源仅 ygo_cards_standard.db + refs/ja-JP-cards.cdb + lua/repo，未使用 520/DIY 包。")


if __name__ == "__main__":
    main()
