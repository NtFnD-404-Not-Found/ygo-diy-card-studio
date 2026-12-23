"""NW 数据集：用官方 OCG 简中（cards.cdb 的 texts.desc）重建「单效果生成」训练集。

与 v4b 的唯一区别是卡文来源：

- v4b：`corpus_v2.db` 的 `desc_zh`（yaml-yugi 镜像的 Master Duel 文本，术语「手牌/舍弃/牌组」）
- **nw**：`cards.cdb` 的 `texts.desc`（官方 OCG 简中，术语「手卡/丢弃/卡组」，15,248 条）

其余（Lua 目标来自官方脚本、切段/剥署名/去风味、权重、留出评测卡）与 v4b 完全一致。
用户口径（2026-12-11）：按 NW 标准重训，520 卡文仍然不参与。

一条样本 = 卡名 + 种类 + 整体效果文本 + 第 i 条文本 → 这一段的效果块。
"""
from __future__ import annotations

import json
import re
import sqlite3
from pathlib import Path

from build_lora_v3 import SYS

ROOT = Path(__file__).resolve().parent
STANDARD = ROOT / "ygo_cards_standard.db"
CARDS = ROOT / "cards.cdb"
SCRIPT_DIRS = [ROOT / "lua" / "repo", ROOT / "ypk520" / "script"]
OUT = ROOT / "lora_data" / "effect_nw.jsonl"

_CREATE = re.compile(r"Effect\.CreateEffect")
_REGISTER = re.compile(r"c:RegisterEffect\s*\(")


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
    if not spans:
        return []
    indents = [len(lines[s]) - len(lines[s].lstrip()) for s, _ in spans]
    cut = min(indents)
    return ["\n".join(lines[s:e]) for (s, e), ind in zip(spans, indents) if ind == cut]


def type_text(typ: int) -> str:
    typ = int(typ or 0)
    if typ & 0x4:
        return "陷阱"
    if typ & 0x2:
        return "魔法"
    return "怪兽"


def load_texts() -> dict[int, tuple[str, str, str, float]]:
    """id -> (name, type_text, desc, weight)，卡文取官方 OCG 简中 cards.cdb。"""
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

    out: dict[int, tuple[str, str, str, float]] = {}
    con = sqlite3.connect(CARDS)
    q = ("select t.id, t.name, t.desc, d.type from texts t "
         "left join datas d on d.id = t.id "
         "where t.desc is not null and t.desc != ''")
    for cid, name, desc, typ in con.execute(q):
        cid = int(cid)
        out[cid] = (
            name or "",
            types.get(cid) or type_text(typ),
            (desc or "").replace("\r\n", "\n"),
            float(weights.get(cid, 1.0)),
        )
    con.close()
    return out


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

    holdout = {int(w["id"]) for w in ee.collect(25, 600)}
    # 干净基准按卡号永久隔离；该清单只含已核实未进入 v4b/NW 的卡。
    clean_manifest = ROOT / "out" / "clean_eval_100_manifest.json"
    if clean_manifest.exists():
        payload = json.loads(clean_manifest.read_text(encoding="utf-8"))
        holdout.update(int(w["id"]) for w in payload["work"])
    print(f"holdout cards (excluded from training): {len(holdout)}")

    texts = load_texts()
    n_cards = n_skip_script = n_skip_count = 0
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
            if len(kept) > 6:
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
