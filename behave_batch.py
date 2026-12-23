# -*- coding: utf-8 -*-
"""behave_batch.py —— 批量行为一致率：官方脚本 vs 生成脚本，同一场景双跑比对消息流

  1. 从 ypk520\\520.cdb 挑「有官方脚本 + 文本简单」的怪兽卡
  2. 用 text2lua 生成 out\\gen\\c<id>.lua
  3. 用 32 位解释器跑 duelcmp 的 fork 模式（两侧各一进程，避免脚本缓存）：
     --dump base.json / --dump cand.json --gen out\\gen，再 --compare
  4. 汇总一致率；不一致的打印首个分叉点

用法：
  .\\.venv\\Scripts\\python.exe behave_batch.py --limit 12 --turns 6
"""
from __future__ import annotations

import argparse
import json
import re
import sqlite3
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
PY32 = ROOT / "edopro" / "py32" / "python.exe"
VENV = ROOT / ".venv" / "Scripts" / "python.exe"
DB = ROOT / "ypk520" / "520.cdb"
SCRIPT_DIR = ROOT / "ypk520" / "script"
GEN_DIR = ROOT / "out" / "gen"
TMP = ROOT / "out" / "_behave"

DIY = re.compile(r"(DIY|DoItYourself|NanoBanana|Lua by)", re.I)
EFF_CREATE = re.compile(r"CreateEffect\s*\(")

# 520 数据源本身不适合作为行为参照的卡；不能用复制官方错误来换取一致率。
REFERENCE_EXCLUSIONS = {
    10105689: "卡文两个效果均编号为①，第二个应为②",
    10111110: "官方 Lua 的墓地回收条件使用未定义变量 id，Duel.GetFlagEffect(tp,id) 报错",
    10111113: "卡文第三个效果误编号为①，应为③",
    13131309: "官方 Lua 未把对象种族写入 Label，GetLabel() 恒为 0，未实现卡文的不同种族限制",
    13501571: "卡文限定对方主要阶段，官方 Lua 未检查回合玩家，双方主要阶段均可发动",
    17700020: "官方 Lua 将 c17700020 误写为不存在的 c177000201，初始化直接失败",
    52020003: "官方 Lua 的取对象效果使用 Duel.SelectTarget，却未设置 EFFECT_FLAG_CARD_TARGET",
}
VALID_DUEL_STATUSES = {"win", "turn_limit"}


def load_dump(dump_path: Path) -> dict:
    return json.loads(dump_path.read_text(encoding="utf-8"))


def official_runtime_errors(dump_path: Path) -> list[str]:
    """官方侧任何 Lua 错误都会使行为参照失效，包括当前引擎不兼容。"""
    return list(load_dump(dump_path).get("logs") or [])


def has_duel_activity(dump_path: Path) -> bool:
    """排除只有抽卡与胜利消息、未实际进行对局的无效对照。"""
    return len(load_dump(dump_path).get("stream") or []) > 2


def has_valid_duel_status(dump_path: Path) -> bool:
    """驱动必须完整跑完对局；未处理消息不能作为行为参照。"""
    return load_dump(dump_path).get("status") in VALID_DUEL_STATUSES


def clean(desc: str) -> str:
    """去掉 DIY 署名行（以 -- 开头），保留全部效果段。"""
    lines = [ln.strip() for ln in (desc or "").replace("\r\n", "\n").split("\n")]
    return "\n".join(ln for ln in lines if ln and not ln.startswith("--"))


def candidates(limit: int, max_len: int = 140, lv_min: int = 1, lv_max: int = 4,
               atk_min: int = 1000, atk_max: int = 2500, simple: bool = True):
    db = sqlite3.connect(str(DB))
    rows = db.execute(
        "select d.id, t.name, t.desc, d.type, d.level, d.atk, d.def"
        " from datas d join texts t on t.id=d.id"
        " where (d.type & 1) and (d.type & 0x2000000)=0"  # 怪兽且非灵摆
        "   and d.level between ? and ? and d.atk between ? and ?"
        "   and t.desc is not null and t.desc<>''"
        " order by d.id", (lv_min, lv_max, atk_min, atk_max)).fetchall()
    out = []
    for cid, name, desc, dtype, level, atk, defense in rows:
        if cid in REFERENCE_EXCLUSIONS:
            continue
        if DIY.search(desc or ""):
            continue
        text = clean(desc)
        if not (15 <= len(text) <= max_len):
            continue
        if not (SCRIPT_DIR / f"c{cid}.lua").exists():
            continue
        # 机制类卡（自定义倒计时/轮数/血狂化状态机）行为依赖专属引擎，暂不支持
        if re.search(r"倒计时|轮数|血狂化", text):
            continue
        # 简单结构：最多一个带圈序号（放宽模式不限制）
        if simple and (text.count("①") > 1 or "②" in text):
            continue
        out.append({"id": cid, "name": name, "text": text,
                    "level": level, "atk": atk, "defense": defense})
        if len(out) >= limit:
            break
    return out


def gen_script(card: dict) -> Path:
    GEN_DIR.mkdir(parents=True, exist_ok=True)
    out = GEN_DIR / f"c{card['id']}.lua"
    cmd = [str(VENV), str(ROOT / "text2lua.py"), card["text"],
           "--id", str(card["id"]), "--name", card["name"], "--out", str(out)]
    r = subprocess.run(cmd, cwd=str(ROOT), capture_output=True, text=True,
                       encoding="utf-8", errors="replace")
    if not out.exists():
        raise RuntimeError((r.stderr or r.stdout or "无输出").strip()[-300:])
    return out


def dump_side(card: dict, path: Path, gen: bool, turns: int):
    cmd = [str(PY32), str(ROOT / "duelcmp.py"),
           "--code", str(card["id"]), "--deck", str(card["id"]),
           "--db", str(DB), "--turns", str(turns), "--dump", str(path)]
    if gen:
        cmd += ["--gen", str(GEN_DIR)]
    r = subprocess.run(cmd, cwd=str(ROOT), capture_output=True, text=True,
                       encoding="utf-8", errors="replace")
    if not path.exists():
        raise RuntimeError((r.stderr or r.stdout or "dump 无产出").strip()[-400:])
    return r


def compare(a: Path, b: Path) -> tuple[bool, str]:
    r = subprocess.run([str(PY32), str(ROOT / "duelcmp.py"),
                        "--compare", str(a), str(b), "-v"],
                       cwd=str(ROOT), capture_output=True, text=True,
                       encoding="utf-8", errors="replace")
    return r.returncode == 0, (r.stdout or "") + (r.stderr or "")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=12)
    ap.add_argument("--pool", type=int, default=150, help="最多尝试多少个候选")
    ap.add_argument("--turns", type=int, default=6)
    ap.add_argument("--json", default="")
    ap.add_argument("--relax", action="store_true",
                    help="放宽候选：1-6 星、ATK 0-3000、正文 ≤200 字")
    a = ap.parse_args()

    TMP.mkdir(parents=True, exist_ok=True)
    if a.relax:
        pool = candidates(a.pool, max_len=200, lv_min=1, lv_max=6,
                          atk_min=0, atk_max=3000, simple=False)
    else:
        pool = candidates(a.pool)
    print(f"候选池 {len(pool)} 张，目标 {a.limit} 张可对照"
          f"（参照数据排除 {len(REFERENCE_EXCLUSIONS)} 张）\n", flush=True)
    rows, excluded = [], []
    skipped = 0
    for c in pool:
        if len(rows) >= a.limit:
            break
        rec = {"id": c["id"], "name": c["name"], "text": c["text"]}
        try:
            off = SCRIPT_DIR / f"c{c['id']}.lua"
            rec["off_eff"] = len(EFF_CREATE.findall(off.read_text(encoding="utf-8")))
            base = TMP / f"base_{c['id']}.json"
            cand = TMP / f"cand_{c['id']}.json"
            dump_side(c, base, False, a.turns)
            errors = official_runtime_errors(base)
            if errors:
                excluded.append({"id": c["id"], "name": c["name"],
                                 "category": "official_runtime_error",
                                 "reason": errors[0]})
                print(f"[官方错误] {c['id']} {c['name']}：{errors[0]}，剔除", flush=True)
                continue
            if not has_duel_activity(base):
                excluded.append({"id": c["id"], "name": c["name"],
                                 "category": "inactive_duel",
                                 "reason": "官方对照仅产生抽卡/胜利消息，未进行有效对局"})
                print(f"[无效] {c['id']} {c['name']}：未进行有效对局，剔除", flush=True)
                continue
            status = load_dump(base).get("status")
            if not has_valid_duel_status(base):
                excluded.append({"id": c["id"], "name": c["name"],
                                 "category": "unsupported_duel",
                                 "reason": f"测试驱动未完整处理对局：{status}"})
                print(f"[不支持] {c['id']} {c['name']}：{status}，剔除", flush=True)
                continue
            path = gen_script(c)
            rec["gen_eff"] = len(EFF_CREATE.findall(path.read_text(encoding="utf-8")))
            dump_side(c, cand, True, a.turns)
            same, detail = compare(base, cand)
            rec["same"] = same
            rec["detail"] = [ln for ln in detail.strip().splitlines() if ln.strip()][:8]
        except Exception as exc:  # noqa: BLE001
            skipped += 1
            continue
        rows.append(rec)
        mark = "一致" if rec["same"] else "分叉"
        print(f"[{len(rows)}/{a.limit}] {c['id']} {c['name']} "
              f"(效果 {rec['gen_eff']}vs{rec['off_eff']}) -> {mark}", flush=True)
        if not rec["same"]:
            for line in rec["detail"][:4]:
                print("    " + line, flush=True)

    ok = sum(1 for r in rows if r["same"] is True)
    bad = len(rows) - ok
    n = ok + bad or 1
    print(f"\n一致 {ok}/{ok + bad} = {100 * ok / n:.1f}%"
          f"（无效官方对照剔除 {len(excluded)} 张，跳过无法生成的 {skipped} 张）")
    if a.json:
        json_path = Path(a.json)
        json_path.write_text(json.dumps(rows, ensure_ascii=False, indent=1),
                             encoding="utf-8")
        excluded_path = json_path.with_name(json_path.stem + "_excluded.json")
        excluded_path.write_text(json.dumps({
            "reference_exclusions": [
                {"id": cid, "reason": reason}
                for cid, reason in REFERENCE_EXCLUSIONS.items()
            ],
            "runtime_or_inactive_exclusions": excluded,
        }, ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"写入 {a.json}；排除记录 {excluded_path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
