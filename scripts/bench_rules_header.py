"""规则引擎自己的"效果头"在 78 个效果样本上有多准（与 GGUF/LoRA 的 65.4% 对齐比较）。

不跑模型：用 luaforge.parse_effects + render 直接出脚本，再和官方脚本块比
SetType/SetCode/Category。这样才知道「AI 判断时点」这层到底值不值得开。
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import eval_effect as ee  # noqa: E402
import luaforge  # noqa: E402

TYPES = re.compile(r"EFFECT_TYPE_[A-Z_]+")
CODES = re.compile(r"EVENT_[A-Z_0-9]+")
CATS = re.compile(r"CATEGORY_[A-Z_]+")


def blocks_of(lua: str) -> list[str]:
    """按 `local e<N>=Effect.CreateEffect(c)` 切出每个效果块。"""
    parts = re.split(r"(?=local e\d+=Effect\.CreateEffect)", lua)
    return [p for p in parts if "Effect.CreateEffect" in p]


def main() -> int:
    work = ee.collect(25, 600)
    n = 0
    agg = {"type": 0, "code": 0, "header": 0, "cat": 0}
    recs = []
    for w in work:
        lua = luaforge.render(luaforge.parse_effects(w["ctx"].split("整体效果文本：")[-1].strip()),
                              w["name"], w["ctx"].split("整体效果文本：")[-1].strip(), "effect")
        got = blocks_of(lua)
        for i, (text, ref) in enumerate(zip(w["texts"], w["blocks"])):
            if i >= len(got):
                continue
            g, r = ee.header(got[i]), ee.header(ref)
            rec = {"id": w["id"], "idx": i + 1, "text": text,
                   "type_match": g["type"] == r["type"],
                   "code_match": g["code"] == r["code"],
                   "header_match": g["type"] == r["type"] and g["code"] == r["code"],
                   "cat_match": g["cat"] == r["cat"],
                   "gen_type": "|".join(sorted(g["type"])),
                   "ref_type": "|".join(sorted(r["type"]))}
            recs.append(rec)
            n += 1
            agg["type"] += rec["type_match"]
            agg["code"] += rec["code_match"]
            agg["header"] += rec["header_match"]
            agg["cat"] += rec["cat_match"]
    print(f"效果数 {n}")
    for k, v in agg.items():
        print(f"  {k}: {v}/{n} = {v / max(n, 1):.1%}")
    out = ROOT / "bench_effect_rules_header.json"
    out.write_text(json.dumps({"n": n, "agg": agg, "recs": recs}, ensure_ascii=False, indent=2),
                   encoding="utf-8")
    print("写入", out.name)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
