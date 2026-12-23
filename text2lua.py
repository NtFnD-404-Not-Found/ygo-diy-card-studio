# -*- coding: utf-8 -*-
"""
text2lua.py —— 效果文本 → ygopro Lua 脚本（CLI）

  python text2lua.py --name 苍之深渊龙 --check --run "从卡组把1只龙族怪兽加入手卡"
  python text2lua.py --kind spell --check "自己墓地没有卡的场合，从卡组把1只龙族怪兽加入手卡"
  python text2lua.py --kind fusion --check "这张卡融合召唤成功时，破坏对方场上1张卡"
  python text2lua.py --refs "丢弃1张手卡，从卡组把1只龙族怪兽加入手卡"   # 看最像的真实脚本
"""
from __future__ import annotations

import argparse
import sys

import lua_sandbox
import luaforge


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("query")
    ap.add_argument("--id", type=int, default=99900001)
    ap.add_argument("--name", default="未命名DIY卡")
    ap.add_argument("--kind", default="effect",
                    choices=["effect", "spell", "trap", "fusion", "synchro", "xyz", "link"])
    ap.add_argument("--check", action="store_true", help="luaparser 语法校验")
    ap.add_argument("--run", action="store_true", help="在沙盒 Lua 里执行一遍")
    ap.add_argument("--refs", action="store_true", help="列出语料里最像的真实脚本")
    ap.add_argument("--reuse", action="store_true", help="从最像的真实脚本借用 filter 谓词")
    ap.add_argument("--llm", action="store_true", help="规则/复用都给不出时，让本地模型改写谓词（同样要过校验）")
    ap.add_argument("--out")
    a = ap.parse_args()

    effects = luaforge.parse_effects(a.query, a.kind)
    gen = luaforge.make_gen() if a.llm else None
    if a.llm and gen is None:
        print("模型不可用，退回规则/复用", file=sys.stderr)
    lua = luaforge.render(effects, a.name, a.query,
                          a.kind if a.kind in ("spell", "trap") else "effect", reuse=a.reuse, gen=gen)
    if "-- 未能从文本识别出可生成的动作" in lua:
        print("注意：文本里没有识别出可生成的动作，已输出空壳脚本，需要手动补全", file=sys.stderr)

    if a.check:
        from luaparser import ast
        ast.parse(lua)
        print("Lua 语法校验通过", file=sys.stderr)
    if a.run:
        issues = lua_sandbox.check(lua)
        if issues:
            print("沙盒执行发现问题：", file=sys.stderr)
            for x in issues:
                print("  -", x, file=sys.stderr)
        else:
            print("沙盒执行通过（效果已注册、SetType/SetCode 齐全）", file=sys.stderr)
    if a.refs:
        for row in luaforge.retrieve(a.query, 3):
            print(f"参考脚本：{row['name']}  c{row['id']}.lua  {row['desc'][:40]}", file=sys.stderr)

    if a.out:
        with open(a.out, "w", encoding="utf-8") as f:
            f.write(f"-- 卡密：{a.id}（另存为 c{a.id}.lua）\n" + lua)
        print(f"写入 {a.out}")
    else:
        print(lua)
    return 0


if __name__ == "__main__":
    sys.exit(main())
