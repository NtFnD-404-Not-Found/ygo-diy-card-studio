"""后端冒烟测试：python tests/test_api.py [--base http://127.0.0.1:8077]"""
from __future__ import annotations

import argparse
import json
import sys
import time
import urllib.error
import urllib.request

CASES = [
    "这张卡特殊召唤成功时，破坏对方场上的1张卡",
    "对方怪兽攻击时，把那个攻击无效并破坏，然后自己抽1张卡",
    "丢弃1张手卡，从卡组把1只龙族怪兽加入手卡",
    "自己主要阶段才能发动，从墓地选1张魔法卡加入手卡；自己抽1张卡",
]
# 规则词典覆盖不到的土话，用来验证"模型兜底"
HARD_CASES = [
    "对面打我时让他那只怪消失，我摸一张",
]


def post(base: str, path: str, payload: dict, timeout: int = 180) -> tuple[int, dict]:
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(base + path, data=data,
                                 headers={"Content-Type": "application/json; charset=utf-8"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read().decode("utf-8") or "{}")


def get(base: str, path: str, timeout: int = 30) -> tuple[int, dict]:
    with urllib.request.urlopen(base + path, timeout=timeout) as r:
        return r.status, json.loads(r.read().decode("utf-8"))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="http://127.0.0.1:8077")
    a = ap.parse_args()
    base = a.base.rstrip("/")

    code, h = get(base, "/health")
    ready = (h.get("model") or {}).get("ready")
    print(f"[health] {code} status={h.get('status')} model_ready={ready} corpus={h.get('corpus')}")
    if code != 200 or h.get("status") != "ok":
        return 1

    failures = 0

    def run(engine: str, q: str) -> None:
        nonlocal failures
        t0 = time.time()
        code, r = post(base, "/api/generate", {"query": q, "engine": engine})
        dt = (time.time() - t0) * 1000
        if code != 200:
            print(f"[FAIL] {engine:5s} {q} -> {code} {r.get('detail')}")
            failures += 1
            return
        cn = r["text_cn"].replace("\n", " | ")
        print(f"[{engine:5s}] {dt:7.0f}ms 实际={r['engine']:5s} {q}")
        print(f"         -> {cn}")
        if r.get("note"):
            print(f"         note: {r['note']}")

    for engine in ("rules", "auto"):
        for q in CASES:
            run(engine, q)

    if ready:
        for q in CASES[:2]:
            run("llm", q)
        for q in HARD_CASES:
            run("auto", q)

    for payload in ({"query": "", "engine": "rules"}, {"query": "今天天气不错", "engine": "rules"}):
        code, r = post(base, "/api/generate", payload)
        ok = code == 422
        print(f"[{'OK' if ok else 'FAIL'}] 边界 {payload['query']!r} -> {code}（期望 422）")
        failures += 0 if ok else 1

    lua_cases = [
        ("丢弃1张手卡，从卡组把1只龙族怪兽加入手卡", "魔法卡", ["SetCost", "REASON_COST+REASON_DISCARD"]),
        ("这张卡同调召唤成功时，自己抽1张卡", "同调", ["AddSynchroProcedure", "EVENT_SPSUMMON_SUCCESS"]),
        ("对方怪兽攻击时，让那个攻击无效并破坏", "陷阱卡", ["EVENT_ATTACK_ANNOUNCE", "CATEGORY_DISABLE"]),
    ]
    for text, kind, tokens in lua_cases:
        t0 = time.time()
        code, r = post(base, "/api/lua", {"text": text, "name": "冒烟测试", "kind": kind})
        dt = (time.time() - t0) * 1000
        if code != 200:
            print(f"[FAIL] lua {text} -> {code} {r.get('detail')}")
            failures += 1
            continue
        missing = [t for t in tokens if t not in r["code"]]
        ok = bool(r.get("ok")) and not missing
        print(f"[{'OK' if ok else 'FAIL'}] lua {dt:6.0f}ms sandbox={'clean' if r['ok'] else r['sandbox']}"
              f" refs={len(r.get('refs') or [])} {text}")
        if missing:
            print(f"         缺少：{missing}")
        failures += 0 if ok else 1

    print("全部通过" if failures == 0 else f"{failures} 个用例失败")
    return 0 if failures == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
