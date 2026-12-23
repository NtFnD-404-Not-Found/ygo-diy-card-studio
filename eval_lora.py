"""用 LoRA 微调后的模型跑同一批 520 卡，和 llama.cpp 基线同口径对比。

用法：
  python eval_lora.py --ids ids_520_100.json --limit 30
  python eval_lora.py --ids ids_520_100.json --run      # 全部，逐卡写 bench_lora_<id>.json
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import torch

import bench_lua
import bench_round3 as r3
import bench_round4 as r4
from bench_520 import load_cards

ROOT = Path(__file__).parent
MAXTOK = 768
BASE = ROOT / "models/Qwen2.5-1.5B-Instruct"
ADAPTER = ROOT / "lora_15b_lua_v1"  # --adapter 可覆盖
TAG = "v1"

SYSTEM = r4.SYSTEM + r4.SYSTEM_V5 + r4.V6 + r4.SYSTEM_V7


def load_model():
    from peft import PeftModel
    from transformers import AutoModelForCausalLM, AutoTokenizer

    tok = AutoTokenizer.from_pretrained(BASE, trust_remote_code=True)
    model = AutoModelForCausalLM.from_pretrained(
        BASE, torch_dtype=torch.bfloat16, device_map={"": 0}, trust_remote_code=True
    )
    model = PeftModel.from_pretrained(model, str(ADAPTER))
    model.eval()
    return tok, model


@torch.no_grad()
def gen(tok, model, system: str, user: str, max_new_tokens: int = 768) -> str:
    msgs = [{"role": "system", "content": system}, {"role": "user", "content": user}]
    text = tok.apply_chat_template(msgs, tokenize=False, add_generation_prompt=True)
    ids = tok(text, return_tensors="pt").to("cuda")
    out = model.generate(**ids, max_new_tokens=max_new_tokens, do_sample=False,
                         temperature=None, top_p=None, pad_token_id=tok.eos_token_id)
    new = out[0][ids["input_ids"].shape[1]:]
    resp = tok.decode(new, skip_special_tokens=True)
    # 只取 ```lua ... ``` 内的内容（没有就原样）
    if "```" in resp:
        parts = resp.split("```")
        for p in parts:
            if "function" in p and "initial_effect" in p:
                return p.split("\n", 1)[1] if "\n" in p else p
    return resp


def run_one(tok, model, row: dict) -> dict:
    h = r4.hints_v4(row["desc"], row["type"])
    user = (bench_lua.FEWSHOT + f"\n参考骨架：\n{r4.format_hints(h)}"
            f"\n\n实际输入：\n卡名：{row['name']}  种类：{row['type']}\n效果文本：{row['desc']}\n输出：\n")
    code = gen(tok, model, SYSTEM, user, MAXTOK)
    issues = r3.structural_issues(code, row["type"], row["desc"])
    best = (r3.syntax_ok(code) * 10 - len(issues), code, issues)
    if issues:
        fix = "\n上一次的输出有以下问题，请逐条修正并完整重写：\n- " + "\n- ".join(issues) + "\n"
        code2 = gen(tok, model, SYSTEM, user + fix, MAXTOK)
        iss2 = r3.structural_issues(code2, row["type"], row["desc"])
        cand = (r3.syntax_ok(code2) * 10 - len(iss2), code2, iss2)
        if cand[0] > best[0]:
            best = cand
    _, code, issues = best
    diff = bench_lua.compare(row["lua"], code)
    res = {"id": row["id"], "name": row["name"], "type": row["type"], "generated": code,
           "residual": issues, "syntax_ok": r3.syntax_ok(code),
           **{k: v for k, v in diff.items() if k not in ("ref_sig", "gen_sig")}}
    (ROOT / f"bench_lora_{TAG}_{row['id']}.json").write_text(json.dumps(res, ensure_ascii=False, indent=2), encoding="utf-8")
    return res


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--ids", default="ids_520_100.json")
    ap.add_argument("--id", type=int, default=0)
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--max-new-tokens", type=int, default=768)
    ap.add_argument("--ids-only", default="")
    ap.add_argument("--adapter", default="lora_15b_lua_v1", help="LoRA adapter 目录")
    ap.add_argument("--tag", default="", help="结果文件前缀，默认取 adapter 名后缀")
    a = ap.parse_args()
    global ADAPTER, TAG
    ADAPTER = ROOT / a.adapter
    TAG = a.tag or a.adapter.split("_")[-1]
    raw = json.loads((ROOT / a.ids).read_text(encoding="utf-8"))
    ids = [int(x) for x in (raw if isinstance(raw, list) else raw.get("ids", []))]
    if a.limit:
        ids = ids[: a.limit]
    global MAXTOK
    MAXTOK = a.max_new_tokens
    if a.id:
        ids = [a.id]
    cards = {c["id"]: c for c in load_cards()}
    tok, model = load_model()
    rows = []
    for i, cid in enumerate(ids, 1):
        if cid not in cards:
            continue
        r = run_one(tok, model, cards[cid])
        rows.append(r)
        print(f"[{i}/{len(ids)}] {cid} syntax={r['syntax_ok']} header={r.get('header_match')} "
              f"effects={r.get('count')}", flush=True)
    n = len(rows)
    for key in ("syntax_ok", "header_match", "category_match"):
        ok = sum(1 for r in rows if r.get(key))
        print(f"{key}: {ok}/{n} = {ok/n:.1%}")
    eq = sum(1 for r in rows if (r.get("count") or [None, None])[0] == (r.get("count") or [None, None])[1])
    print(f"效果数一致: {eq}/{n} = {eq/n:.1%}")
    print("调用重合:", round(sum(r.get("call_overlap", 0) for r in rows) / n, 3))


if __name__ == "__main__":
    main()

