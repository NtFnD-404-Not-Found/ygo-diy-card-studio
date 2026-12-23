# -*- coding: utf-8 -*-
"""取对象建模覆盖率抽样：含「以…为/作为对象」的卡里，生成结果带 SelectTarget 的比例。

用法：python scripts/target_cover.py [--db ypk520/520.cdb] [--sample 300]
"""
import argparse
import os
import random
import re
import sqlite3
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import luaforge  # noqa: E402

PAT = re.compile(r"以(.{1,80}?)(?:为|作为)对象")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default=os.path.join(ROOT, "ypk520", "520.cdb"))
    ap.add_argument("--sample", type=int, default=300)
    args = ap.parse_args()

    random.seed(42)
    con = sqlite3.connect(args.db)
    rows = con.execute(
        "select d.id, t.desc, d.type from datas d join texts t on t.id=d.id "
        "where t.desc like '%对象%'").fetchall()
    con.close()
    rows = [r for r in rows if r[1] and PAT.search(r[1])]
    random.shuffle(rows)
    sample = rows[:args.sample]

    hit = multi = hit_multi = special = hit_special = 0
    fails = []
    for cid, desc, ctype in sample:
        kind = "trap" if ctype & 0x4 else ("spell" if ctype & 0x2 else "effect")
        try:
            lua = luaforge.render(luaforge.parse_effects(desc, kind=kind), "测试卡", desc, kind)
        except Exception as exc:  # noqa: BLE001
            fails.append((cid, str(exc)[:60]))
            continue
        got = "Duel.SelectTarget" in lua
        hit += got
        if re.search(r"[2-9２-９两]张", desc):
            multi += 1
            hit_multi += got
        if "特殊召唤" in desc:
            special += 1
            hit_special += got
        if not got:
            fails.append((cid, "no_select"))

    n = max(1, len(sample))
    print("sample=%d hit=%d (%.1f%%)" % (len(sample), hit, 100.0 * hit / n))
    print("multi=%d hit=%d  special=%d hit=%d" % (multi, hit_multi, special, hit_special))
    for cid, why in fails[:10]:
        print(" fail", cid, why)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
