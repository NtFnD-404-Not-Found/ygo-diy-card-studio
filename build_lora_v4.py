"""v4 数据集：在 v3「单效果生成」的基础上修数据源与对齐噪声。

相对 v3 的三处改动：

1. **文本换成官方库**：v3 用 `ygo_cards_standard.db` 的 `desc_norm`（含译文/DIY 文本），
   v4 用 `corpus_v2.db` 的 `desc_zh`（yaml-yugi 镜像的 Master Duel 文本，14,364 张）。
   注意：`ypk520\520.cdb` 只提供官方脚本与 type 位掩码，**它的卡文不参与训练**。
2. **切段前先剥掉不是效果的行**：DIY 署名行、`这个卡名的①②…` 总述句、规则说明句
   （复用 `luaforge._strip_notes`），再扔掉纯风味段（`luaforge._is_flavor`）。
   v3 里这些行要么让「段数 != 块数」而整卡被丢弃，要么（两侧恰好相等时）把风味段
   配给一个真实效果块，是训练样本里最主要的错配来源。
3. **只保留像效果的块**：块里必须出现 `EFFECT_TYPE_`，否则（纯辅助函数 / 空块）跳过整卡。

一条样本仍然 = 卡名 + 种类 + 整体效果文本 + 第 i 条文本 → 这一段的效果块。
权重沿用 `ygo_cards_standard.db` 的 weight（越新越高），没有记录的按 1。
"""
from __future__ import annotations

import json
import re
import sqlite3
from pathlib import Path

# 与评测脚本 eval_effect.py 用同一个 system 提示，避免训练/评测提示不一致
from build_lora_v3 import SYS

ROOT = Path(__file__).resolve().parent
STANDARD = ROOT / "ygo_cards_standard.db"
CORPUS = ROOT / "corpus_v2.db"
CDB520 = ROOT / "ypk520" / "520.cdb"
SCRIPT_DIRS = [ROOT / "lua" / "repo", ROOT / "ypk520" / "script"]
OUT = ROOT / "lora_data" / "effect_v4b.jsonl"

_CREATE = re.compile(r"Effect\.CreateEffect")
_REGISTER = re.compile(r"c:RegisterEffect\s*\(")


def kind_of(t: str) -> str:
    if "魔法" in t:
        return "魔法"
    if "陷阱" in t:
        return "陷阱"
    return "怪兽"


def blocks(lua: str) -> list[str]:
    """切出效果块，只保留顶层注册。

    官方脚本常在某个效果内部用函数再注册辅助效果（行缩进更深，如 41546、62121），
    这些辅助块在文本里没有独立条目，留着会让「段数 == 块数」永远对不上。
    顶层 = `Effect.CreateEffect` 行缩进最小的一批。
    """
    lines = lua.splitlines()
    spans, start = [], None
    for i, ln in enumerate(lines):
        if start is None and _CREATE.search(ln):
            start = i
        elif start is not None and _REGISTER.search(ln):
            spans.append((start, i + 1))
            start = None
    if not spans:
        return []
    indents = [len(lines[s]) - len(lines[s].lstrip()) for s, _ in spans]
    cut = min(indents)
    return ["\n".join(lines[s:e]) for (s, e), ind in zip(spans, indents) if ind == cut]


def load_texts() -> dict[int, tuple[str, str, str, float]]:
    """id -> (name, type_text, desc, weight)。

    卡文一律取 `corpus_v2.db`（MD 文本）；`520.cdb` 只用来补 datas.type 位掩码，
    不读它的卡文（用户口径：520 的文本不参与训练）。种类优先用标准库的 type_text。
    """
    weights: dict[int, float] = {}
    types: dict[int, str] = {}
    try:
        con = sqlite3.connect(STANDARD)
        for cid, ttype, w in con.execute("select id, type_text, weight from cards"):
            types[int(cid)] = ttype or ""
            if w is not None:
                weights[int(cid)] = float(w)
        con.close()
    except Exception as exc:  # noqa: BLE001
        print(f"  [warn] 标准库读取失败：{exc}")

    try:
        con = sqlite3.connect(CDB520)
        for cid, typ in con.execute("select id, type from datas"):
            if not types.get(int(cid)):
                types[int(cid)] = type_text(typ)
        con.close()
    except Exception as exc:  # noqa: BLE001
        print(f"  [warn] 520 位掩码读取失败：{exc}")

    out: dict[int, tuple[str, str, str, float]] = {}
    con = sqlite3.connect(CORPUS)
    q = "select id, name_zh, desc_zh, weight from cards where desc_zh is not null and desc_zh != ''"
    for cid, name, desc, w in con.execute(q):
        cid = int(cid)
        out[cid] = (
            name or "",
            types.get(cid, "怪兽"),
            (desc or "").replace("\r\n", "\n"),
            float(w or weights.get(cid, 1.0)),
        )
    con.close()
    return out


def type_text(typ: int) -> str:
    """520.cdb 的 type 是位掩码，转成给人看的种类。"""
    typ = int(typ or 0)
    if typ & 0x4:
        return "陷阱"
    if typ & 0x2:
        return "魔法"
    return "怪兽"


def script_of(cid: int) -> str | None:
    for d in SCRIPT_DIRS:
        p = d / f"c{cid}.lua"
        if p.exists():
            return p.read_text(encoding="utf-8", errors="replace")
    return None


def main() -> None:
    import eval_effect as ee
    import header_knn
    import luaforge

    # 评测基准（scripts/bench_rules_header.py / eval_effect.py 用的那 25 张卡）必须留出：
    # 训练文本来自 corpus_v2、评测样本来自 520.cdb，两者不同源；但脚本与卡池有重叠，
    # 留出后对比仍然干净。
    holdout = {int(w["id"]) for w in ee.collect(25, 600)}
    print(f"holdout cards (excluded from training): {len(holdout)}")

    texts = load_texts()
    n_cards = n_skip_script = n_skip_count = n_skip_flavor = 0
    n_samples = 0
    flavor_dropped = 0
    n_holdout = 0

    OUT.parent.mkdir(exist_ok=True)
    with OUT.open("w", encoding="utf-8") as f:
        for cid, (name, ttype, desc, weight) in sorted(texts.items()):
            if cid in holdout:
                n_holdout += 1
                continue
            lua = script_of(cid)
            if lua is None:
                n_skip_script += 1
                continue
            bs = blocks(lua)
            if not bs or any("EFFECT_TYPE_" not in b for b in bs):
                n_skip_script += 1
                continue

            cleaned = luaforge._strip_notes(desc)
            segs = header_knn.split_effects(cleaned)
            if not segs:
                n_skip_count += 1
                continue
            kept = [s for s in segs if not luaforge._is_flavor(s)]
            flavor_dropped += len(segs) - len(kept)
            if len(kept) != len(bs):
                n_skip_count += 1
                continue
            if len(kept) > 6:  # 极长卡文本 -> 上下文吃掉大半，收益低
                n_skip_count += 1
                continue

            kind = kind_of(ttype)
            ctx = f"卡名：{name}\n种类：{kind} 卡\n整体效果文本：{cleaned}\n"
            for i, (b, t) in enumerate(zip(bs, kept), 1):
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
                n_samples += 1
            n_cards += 1

    print(f"cards used={n_cards} samples={n_samples}")
    print(f"skipped: no_script={n_skip_script} count_mismatch={n_skip_count} holdout={n_holdout}")
    print(f"flavor segments dropped={flavor_dropped}")
    print(f"out={OUT}  {OUT.stat().st_size / 1024 / 1024:.1f} MB")


if __name__ == "__main__":
    main()
