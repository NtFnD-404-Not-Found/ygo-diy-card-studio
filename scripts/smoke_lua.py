# -*- coding: utf-8 -*-
"""smoke_lua.py —— 文本→Lua 稳定性冒烟：统计异常 / 空壳 / 沙盒失败 / 未识别动作

    python scripts/smoke_lua.py --limit 300
    python scripts/smoke_lua.py --db ypk520/520.cdb --limit 0 --json out/smoke_lua.json

对每张卡走一遍真实生成链路（parse_effects → render → lua_sandbox.check），
只统计不修改代码；`--json` 落盘逐卡结果，「未识别片段」用来指导补 ACTIONS。
"""
from __future__ import annotations

import argparse
import collections
import json
import re
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import lua_sandbox            # noqa: E402
import luaforge               # noqa: E402

STUB_MARK = "未能从文本识别出可生成的动作"
DIY = re.compile(r"^(?:--|——|·|・|※|DIY|Lua|Script|DoItYourself)", re.I)

EFFECT_TYPES = {1: "monster", 2: "spell", 4: "trap"}


def clean(desc: str) -> str:
    lines = [ln.strip() for ln in (desc or "").splitlines()]
    keep = [ln for ln in lines if ln and not DIY.match(ln)]
    return "\n".join(keep).strip()


def kind_of(ctype: int) -> str:
    if ctype & 4:
        return "trap"
    if ctype & 2:
        return "spell"
    return "effect"


def segments(text: str) -> list[str]:
    try:
        import header_knn
        return [s.strip() for s in header_knn.split_effects(text) if s.strip()]
    except Exception:
        return [text]


def unknown_lead(seg: str) -> str:
    """取片段里第一个「动作位置」的特征词，供直方图聚合。"""
    s = re.sub(r"^[①②③④⑤⑥⑦⑧⑨⑩]", "", seg.strip())
    s = re.sub(r"^(?:这个卡名的|这张卡的|自己|对方|双方|把|从|：|:)+", "", s)
    return s[:12]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default="ypk520/520.cdb")
    ap.add_argument("--limit", type=int, default=300, help="0=全部")
    ap.add_argument("--json", default="out/smoke_lua.json")
    a = ap.parse_args()

    db = ROOT / a.db if not Path(a.db).is_absolute() else Path(a.db)
    con = sqlite3.connect(str(db))
    sql = ("select d.id, t.name, t.desc, d.type from datas d join texts t on d.id=t.id "
           "where t.desc is not null and t.desc<>'' order by d.id")
    rows = con.execute(sql).fetchall()
    if a.limit:
        rows = rows[: a.limit]

    stats = collections.Counter()
    unknown = collections.Counter()
    samples = {"crash": [], "stub": [], "sandbox": []}
    recs = []
    for cid, name, desc, ctype in rows:
        text = clean(desc)
        if not text:
            stats["empty_text"] += 1
            continue
        kind = kind_of(ctype)
        rec = {"id": cid, "name": name, "kind": kind, "effects": 0, "stub": False,
               "crash": None, "sandbox": [], "actions": 0, "unknown": []}
        try:
            effs = luaforge.parse_effects(text, kind if kind != "effect" else None)
            rec["effects"] = len(effs)
            code = luaforge.render(effs, name, text, kind)
            rec["actions"] = sum(len([s for s in e.steps if s.actions]) for e in effs)
        except BaseException as exc:  # SystemExit 也算崩
            rec["crash"] = f"{type(exc).__name__}: {exc}"
            if len(samples["crash"]) < 8:
                samples["crash"].append({"id": cid, "name": name, "err": rec["crash"]})
            stats["crash"] += 1
            recs.append(rec)
            continue
        if STUB_MARK in code:
            rec["stub"] = True
            stats["stub"] += 1
            if len(samples["stub"]) < 8:
                samples["stub"].append({"id": cid, "name": name, "text": text[:60]})
        elif "没有需要生成的效果" in code:
            rec["empty"] = True
            stats["no_effect"] += 1
        else:
            stats["ok"] += 1
        try:
            probs = lua_sandbox.check(code)
        except BaseException as exc:
            probs = [f"沙盒异常 {type(exc).__name__}: {exc}"]
        if probs:
            rec["sandbox"] = probs
            stats["sandbox_fail"] += 1
            if len(samples["sandbox"]) < 8:
                samples["sandbox"].append({"id": cid, "name": name, "problems": probs[:3]})
        if rec["stub"] or not rec["actions"]:
            for seg in segments(text)[:3]:
                sub = luaforge.parse_effects(seg)
                if not any(s.actions for e in sub for s in e.steps):
                    lead = unknown_lead(seg)
                    unknown[lead] += 1
                    rec["unknown"].append(seg[:40])
        recs.append(rec)

    total = len(recs)
    print(f"样本 {total} 张（{db.name}）")
    print(f"  生成成功 {stats['ok']}（{stats['ok']/max(total,1):.1%}）")
    print(f"  空壳（识别不出动作） {stats['stub']}（{stats['stub']/max(total,1):.1%}）")
    print(f"  无效果（风味/素材/规则文本） {stats['no_effect']}（{stats['no_effect']/max(total,1):.1%}）")
    print(f"  抛异常 {stats['crash']}（{stats['crash']/max(total,1):.1%}）")
    print(f"  沙盒有问题 {stats['sandbox_fail']}（{stats['sandbox_fail']/max(total,1):.1%}）")
    if unknown:
        print("\n未识别片段特征词 top 20：")
        for lead, n in unknown.most_common(20):
            print(f"  {n:4d}  {lead}")
    for key, label in (("crash", "抛异常样本"), ("stub", "空壳样本"), ("sandbox", "沙盒失败样本")):
        if samples[key]:
            print(f"\n{label}：")
            for s in samples[key]:
                print("  ", json.dumps(s, ensure_ascii=False)[:200])

    out = ROOT / a.json
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps({
        "db": str(db), "total": total, "stats": dict(stats),
        "unknown_top": unknown.most_common(100), "samples": samples, "recs": recs,
    }, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"\n明细写入 {out.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
