# -*- coding: utf-8 -*-
"""全量「生成脚本 vs 官方脚本」结构相似度统计。

对 520.cdb 每张卡：
- 生成一次 Lua（规则引擎，不跑沙盒）
- 读官方 lua/repo/c<id>.lua
- 比较：效果块数、每个效果的 SetType / SetCode / SetCategory、动作 API 集合
输出 docs/script_similarity.md + out/script_similarity.json
"""
from __future__ import annotations

import json
import re
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import luaforge  # noqa: E402
from ygoengine import corpus  # noqa: E402

DB = ROOT / "ygo_cards_standard.db"
REPO = ROOT / "lua" / "repo"
MD = ROOT / "docs" / "script_similarity.md"
JSON_OUT = ROOT / "out" / "script_similarity.json"

BLOCK_RE = re.compile(r"Effect\.CreateEffect\(c\)")
TYPE_RE = re.compile(r"SetType\(([^)]*)\)")
CODE_RE = re.compile(r"SetCode\(([A-Z][A-Z0-9_]*)\)")
CAT_RE = re.compile(r"SetCategory\(([^)]*)\)")
API_RE = re.compile(r"\bDuel\.([A-Z][A-Za-z]*)")


def effects_of(src: str) -> list[dict]:
    out = []
    for block in BLOCK_RE.split(src)[1:]:
        # 每个块只取到 RegisterEffect 为止
        block = block.split("RegisterEffect")[0]
        types = sorted(t.strip() for t in TYPE_RE.findall(block)[:1][0].split("+") if t.strip()) if TYPE_RE.search(block) else []
        code = CODE_RE.search(block)
        cat = CAT_RE.search(block)
        out.append({
            "types": types,
            "code": code.group(1) if code else "",
            "category": cat.group(1) if cat else "",
        })
    return out


def main() -> int:
    db = sqlite3.connect(DB)
    rows = db.execute("select id, desc_norm, type_text from cards where desc_norm is not null and desc_norm<>''").fetchall()
    db.close()

    stat = {"cards": 0, "with_script": 0, "count_ok": 0, "type_ok": 0, "code_ok": 0,
            "cat_ok": 0, "api_ok": 0, "effects_gen": 0, "effects_off": 0}
    detail = []
    for cid, desc, ttext in rows:
        # 卡种决定魔法/陷阱/怪兽的模板分支（type_text 例如「魔法/速攻」「怪兽/效果」）
        kind = "spell" if "魔法" in (ttext or "") else ("trap" if "陷阱" in (ttext or "") else "effect")
        text = (desc or "").strip()
        if not text:
            continue
        stat["cards"] += 1
        path = REPO / f"c{cid}.lua"
        if not path.exists():
            continue
        stat["with_script"] += 1
        official = path.read_text(encoding="utf-8", errors="ignore")
        try:
            effs = luaforge.parse_effects(text, kind)
            lua = luaforge.render(effs, "", text, kind, allow_stub=True)
        except Exception as exc:  # 单卡异常不能中断全量
            detail.append({"id": cid, "error": repr(exc)})
            continue
        gen = effects_of(lua)
        off = effects_of(official)
        stat["effects_gen"] += len(gen)
        stat["effects_off"] += len(off)
        count_ok = len(gen) == len(off)
        stat["count_ok"] += int(count_ok)
        pairs = list(zip(gen, off))
        if pairs:
            type_ok = all(g["types"] == o["types"] for g, o in pairs) and count_ok
            code_ok = all(g["code"] == o["code"] for g, o in pairs) and count_ok
            cat_ok = all(g["category"] == o["category"] for g, o in pairs) and count_ok
            stat["type_ok"] += int(type_ok)
            stat["code_ok"] += int(code_ok)
            stat["cat_ok"] += int(cat_ok)
            api_gen = set(API_RE.findall(lua))
            api_off = set(API_RE.findall(official))
            api_ok = bool(api_gen & api_off) and count_ok
            stat["api_ok"] += int(api_ok)
            if not type_ok and len(detail) < 25:
                detail.append({"id": cid, "gen_types": [g["types"] for g in gen],
                               "off_types": [o["types"] for o in off]})

    n = stat["with_script"] or 1
    lines = ["# 生成脚本 vs 官方脚本：全量结构相似度", ""]
    lines.append(f"- 有官方脚本的卡：{stat['with_script']:,}（占 {stat['cards']:,} 张的 {stat['with_script']/stat['cards']:.1%}）")
    lines.append(f"- 效果块数一致：{stat['count_ok']:,}（{stat['count_ok']/n:.1%}）")
    lines.append(f"- SetType 一致：{stat['type_ok']:,}（{stat['type_ok']/n:.1%}）")
    lines.append(f"- SetCode 一致：{stat['code_ok']:,}（{stat['code_ok']/n:.1%}）")
    lines.append(f"- SetCategory 一致：{stat['cat_ok']:,}（{stat['cat_ok']/n:.1%}）")
    lines.append(f"- 动作 API 有交集：{stat['api_ok']:,}（{stat['api_ok']/n:.1%}）")
    lines.append(f"- 生成效果块 {stat['effects_gen']:,} 个，官方 {stat['effects_off']:,} 个")
    lines.append("")
    lines.append("## 最典型的 SetType 偏差（前 25 张）")
    lines.append("")
    for d in detail:
        if "error" in d:
            lines.append(f"- `{d['id']}` 异常：{d['error']}")
        else:
            lines.append(f"- `{d['id']}` 生成 {d['gen_types']} vs 官方 {d['off_types']}")
    MD.write_text("\n".join(lines) + "\n", encoding="utf-8")
    JSON_OUT.write_text(json.dumps({"stat": stat, "detail": detail}, ensure_ascii=False, indent=2),
                        encoding="utf-8")
    print(json.dumps(stat, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
