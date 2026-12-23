"""检查「标准化文本」这条链路（与桌面版 /api/normalize 完全同一套函数）。

用法：
    .\.venv\Scripts\python.exe scripts\check_normalize.py            # 内置样例
    .\.venv\Scripts\python.exe scripts\check_normalize.py --text "..." --limit 200

它只调 textnorm.expand_names → rules21.apply → textsim.fit，不联网、不加载模型，
方便判断某段 DIY 文本被哪几条规则改写了。
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import rules21  # noqa: E402
import textnorm  # noqa: E402
import textsim  # noqa: E402

SAMPLES = [
    "生物质卡召唤成功时，从卡组把1张「生物质」魔法卡加入手卡。",
    "这张卡进行攻击宣言时，对方玩家不能发动魔法·陷阱卡的效果。",
    "自己场上存在的这张卡被破坏的场合才能发动，从自己墓地选择1只怪兽特殊召唤。",
    "只要这张卡在怪兽区域存在，对手不能把这张卡作为效果的对象。",
]


def normalize(raw: str, limit: int = 200) -> dict:
    names = textnorm.load_names(ROOT / "names.json")
    if names:
        rules21._KNOWN_NAMES = set(names) | set(names.values())
    text = textnorm.expand_names(raw, names)
    hits = []
    for code, name, fn in rules21.FIXES:
        try:
            if fn(text) != text:
                hits.append((code, name))
        except Exception:
            pass
    out = rules21.apply(text)
    out, compressed = textsim.compress(out)
    return {
        "raw": raw,
        "text": out,
        "chars": textsim.count_chars(out),
        "over_limit": textsim.count_chars(out) > limit,
        "hits": hits,
        "compressed": compressed,
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--text", help="要标准化的文本")
    ap.add_argument("--limit", type=int, default=200)
    args = ap.parse_args()
    samples = [args.text] if args.text else SAMPLES
    bad = 0
    for raw in samples:
        r = normalize(raw, args.limit)
        hits = "/".join(c for c, _ in r["hits"]) or "无"
        print(f"原文：{r['raw']}")
        print(f"标准：{r['text']}")
        print(f"字数：{r['chars']}  超限：{'是' if r['over_limit'] else '否'}"
              f"  命中：{hits}  压缩：{'/'.join(r['compressed']) or '无'}")
        print("-" * 60)
        if not r["text"]:
            bad += 1
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
