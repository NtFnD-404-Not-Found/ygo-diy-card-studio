"""用真实 Lua 脚本反过来纠正效果文本。

思路：脚本里每个效果是确定存在的，用它校准「文本应该切成几段、哪几句是一段」，
把 520 包里常见的「前置句混进 ①」「多个动作挤在 ①」这类切分错误修掉。

用法：
  python textfix.py --ids ids_520_100.json            # 统计纠正前后的切分一致率
  python textfix.py --id 11560718                     # 打印单卡纠正前后对照
"""
from __future__ import annotations

import argparse
import json
import re
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

import bench_lua
import luaforge
import rules21

CDB = ROOT / "ypk520" / "520.cdb"
SCRIPTS = ROOT / "ypk520" / "script"

NUMBER_RE = re.compile(r"(?:^|\n)\s*([①-⑩]|\d+[.、)）])\s*[:：]?\s*")
CIRCLED = "①②③④⑤⑥⑦⑧⑨⑩"
ACTION_WORDS = set(luaforge.ACTIONS) | {"特殊召唤", "发动", "变成", "上升", "下降", "无效"}

META_LINE = re.compile(r"内置字段|DoItYourself|(?i:LUA BY)|DIY|署名|^PID=|卡名[:：]|种类[:：]|ATK[:：]")
PREAMBLE = re.compile(r"^(这个卡名|这张卡名)")


def clean_lines(text: str) -> str:
    return "\n".join(ln for ln in text.splitlines() if not META_LINE.search(ln))


def load_card(cid: int) -> dict | None:
    con = sqlite3.connect(CDB)
    row = con.execute(
        "select t.name, t.desc, d.type from datas d join texts t on d.id=t.id where d.id=?", (cid,)
    ).fetchone()
    con.close()
    if not row:
        return None
    name, desc, _typ = row
    p = SCRIPTS / f"c{cid}.lua"
    if not p.exists():
        return None
    return {"id": cid, "name": name or "", "desc": (desc or "").strip(),
            "lua": p.read_text(encoding="utf-8", errors="replace")}


def strip_credit(text: str) -> str:
    """截到最后一个以句末标点结尾的行，丢掉署名。"""
    lines = text.splitlines()
    cut = 0
    for i, ln in enumerate(lines):
        if ln.strip().endswith(("。", "！", "？")):
            cut = i + 1
    return "\n".join(lines[:cut]).strip() if cut else text.strip()


def split_segments(text: str) -> list[str]:
    """按 ①②③ 切段；编号前的文字作为第 0 段（前置句）。"""
    parts = NUMBER_RE.split(text)
    # parts: [前置, 编号1, 内容1, 编号2, 内容2, ...]
    pre = parts[0].strip()
    segs = []
    for i in range(1, len(parts), 2):
        segs.append(parts[i + 1].strip())
    return ([pre] if pre else []) + segs


def has_action(seg: str) -> bool:
    return any(w in seg for w in ACTION_WORDS)


def fix_segments(segs: list[str], want: int) -> list[str]:
    """把段数对齐到脚本效果数。

    - 先删掉元信息行与「这个卡名的…1回合1次」这类前置句（不是独立效果）；
    - 段数还多：把无动作词的段并进上一段；
    - 段数少了：在「。那之后」或动作动词前断句。
    """
    out = [clean_lines(s).strip() for s in segs]
    out = [s for s in out if s]
    # 前置句并到前一段
    merged: list[str] = []
    for s in out:
        if PREAMBLE.match(s):
            if merged:
                merged[-1] = merged[-1] + "\n" + s
            continue
        merged.append(s)
    out = merged
    if len(out) == want:
        return out
    if len(out) > want:
        kept = [s for s in out if has_action(s)]
        if len(kept) >= want:
            out = kept
    while len(out) > want and len(out) > 1:
        out[-2] = out[-2] + "\n" + out[-1]
        out.pop()
    # 段数不足时不强行按句号劈开：那会把「那之后」这类同一效果内的转折劈成两条效果，
    # 宁可保持不一致，交给模型/人工判断。
    return out


def to_text(segs: list[str]) -> str:
    body = "\n".join(f"{CIRCLED[i] if i < 10 else i + 1}：{s}" for i, s in enumerate(segs))
    return rules21.apply(body)


def normalize(desc: str) -> str:
    return rules21.apply(strip_credit(desc))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--id", type=int)
    ap.add_argument("--ids", default="ids_520_100.json")
    args = ap.parse_args()

    if args.id:
        card = load_card(args.id)
        if not card:
            print("not found")
            return 2
        ref = bench_lua.fingerprint(card["lua"])["effects"]
        segs = split_segments(card["desc"])
        fixed = fix_segments(segs, len(ref))
        print("卡:", card["id"], card["name"], "| 脚本效果数", len(ref))
        print("--- 纠正前", len(segs), "段 ---")
        for s in segs:
            print(" ", repr(s[:80]))
        print("--- 纠正后", len(fixed), "段 ---")
        print(to_text(fixed))
        return 0

    ids_file = ROOT / args.ids
    ids = json.loads(ids_file.read_text(encoding="utf-8"))["ids"]
    done = [cid for cid in ids if (ROOT / f"bench_520_{cid}.json").exists()]
    before = after = 0
    for cid in done:
        card = load_card(cid)
        if not card:
            continue
        ref = bench_lua.fingerprint(card["lua"])["effects"]
        raw = split_segments(card["desc"])
        if len(raw) == len(ref):
            before += 1
        fixed = fix_segments(raw, len(ref))
        if len(fixed) == len(ref):
            after += 1
    n = len(done)
    print(f"已完成样本 {n} 张")
    print(f"纠正前切分段数与脚本效果数一致: {before}/{n} = {before / n:.1%}")
    print(f"纠正后切分段数与脚本效果数一致: {after}/{n} = {after / n:.1%}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
