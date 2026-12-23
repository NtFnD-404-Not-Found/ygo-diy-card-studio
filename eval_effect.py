"""效果级评测：卡面上下文 + 单条效果文本 → 该效果的 Lua 块，比对效果头。

和 eval_lora.py 的区别：eval_lora 让模型写**整卡脚本**；本脚本按 lora_data/effect_v3.jsonl
的训练口径，一次只让模型写**一个效果块**，直接算"效果级头匹配率"（SetType/SetCode/Category），
这才是 v3 该被评估的任务。

样本来源：ypk520\\520.cdb 的卡文 + ypk520\\script 的官方脚本，只取「文本段数 == 官方效果块数」
的卡（否则对不齐）。段数用 header_knn.split_effects，和训练集口径一致。

用法：
  python eval_effect.py --adapter lora_15b_eff_v3b --tag v3 --limit 30
  python eval_effect.py --adapter lora_15b_lua_v1 --tag v1 --limit 30
  python eval_effect.py --adapter lora_15b_lua_v2 --tag v2 --limit 30
"""
from __future__ import annotations

import argparse
import json
import re
import sqlite3
from pathlib import Path

import torch

import bench_round3 as r3
from build_lora_v3 import SYS, blocks as legacy_blocks
from build_lora_v4 import blocks, kind_of

ROOT = Path(__file__).resolve().parent
DB = ROOT / "ypk520" / "520.cdb"
SCRIPT = ROOT / "ypk520" / "script"
BASE = ROOT / "models/Qwen2.5-1.5B-Instruct"
DIY = re.compile(r"(DIY|DoItYourself|NanoBanana|Lua by)", re.I)

TYPES = re.compile(r"EFFECT_TYPE_[A-Z_]+")
CODES = re.compile(r"EVENT_[A-Z_0-9]+")
CATS = re.compile(r"CATEGORY_[A-Z_]+")
CREATE = re.compile(r"Effect\.CreateEffect")


def clean(desc: str) -> str:
    lines = [ln.strip() for ln in (desc or "").replace("\r\n", "\n").split("\n")]
    return "\n".join(ln for ln in lines if ln and not ln.startswith("--"))


def collect(need: int, scan: int) -> list[dict]:
    import header_knn

    db = sqlite3.connect(str(DB))
    rows = db.execute(
        "select d.id, t.name, t.desc, d.type from datas d join texts t on t.id=d.id"
        " where t.desc is not null and t.desc<>'' order by d.id").fetchall()
    out = []
    for cid, name, desc, dtype in rows[:scan]:
        if DIY.search(desc or ""):
            continue
        text = clean(desc)
        if not text:
            continue
        p = SCRIPT / f"c{cid}.lua"
        if not p.exists():
            continue
        lua = p.read_text(encoding="utf-8", errors="replace")
        bl = blocks(lua)
        # 旧版切块会包含效果处理内部注册的辅助效果。为避免文本段与 Lua 块错位，
        # 干净基准保守排除所有含内部注册块的卡，而不是把辅助块当作独立卡面效果。
        if len(legacy_blocks(lua)) != len(bl):
            continue
        texts = header_knn.split_effects(text)
        if not bl or not texts or len(bl) != len(texts) or len(texts) > 4:
            continue
        kind = kind_of({1: "怪兽", 2: "魔法", 4: "陷阱"}.get((dtype or 0) & 7, "怪兽"))
        out.append({"id": cid, "name": name,
                    "ctx": f"卡名：{name}\n种类：{kind} 卡\n整体效果文本：{text}\n",
                    "texts": texts, "blocks": bl})
        if len(out) >= need:
            break
    return out


def load_model(adapter: Path):
    from peft import PeftModel
    from transformers import AutoModelForCausalLM, AutoTokenizer

    tok = AutoTokenizer.from_pretrained(BASE, trust_remote_code=True)
    model = AutoModelForCausalLM.from_pretrained(
        BASE, torch_dtype=torch.bfloat16, device_map={"": 0}, trust_remote_code=True
    )
    model = PeftModel.from_pretrained(model, str(adapter))
    model.eval()
    return tok, model


@torch.no_grad()
def gen(tok, model, user: str, max_new_tokens: int) -> str:
    msgs = [{"role": "system", "content": SYS}, {"role": "user", "content": user}]
    text = tok.apply_chat_template(msgs, tokenize=False, add_generation_prompt=True)
    ids = tok(text, return_tensors="pt").to("cuda")
    out = model.generate(**ids, max_new_tokens=max_new_tokens, do_sample=False,
                         temperature=None, top_p=None, pad_token_id=tok.eos_token_id)
    new = out[0][ids["input_ids"].shape[1]:]
    return tok.decode(new, skip_special_tokens=True).strip()


def header(block: str) -> dict:
    return {"type": set(TYPES.findall(block)), "code": set(CODES.findall(block)),
            "cat": set(CATS.findall(block))}


def compare_block(gen_text: str, ref_block: str) -> dict:
    g, r = header(gen_text), header(ref_block)
    return {
        "type_match": g["type"] == r["type"],
        "code_match": g["code"] == r["code"],
        "header_match": g["type"] == r["type"] and g["code"] == r["code"],
        "cat_match": g["cat"] == r["cat"],
        "gen_type": "|".join(sorted(g["type"])),
        "ref_type": "|".join(sorted(r["type"])),
        "gen_code": "|".join(sorted(g["code"])),
        "ref_code": "|".join(sorted(r["code"])),
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=30, help="评估多少张卡")
    ap.add_argument("--scan", type=int, default=2000, help="从 520.cdb 前多少张里挑")
    ap.add_argument("--max-new-tokens", type=int, default=256)
    ap.add_argument("--adapter", default="lora_15b_eff_v3b")
    ap.add_argument("--tag", default="")
    ap.add_argument("--no-resume", action="store_true")
    a = ap.parse_args()

    tag = a.tag or a.adapter.split("_")[-1]
    work = collect(a.limit, a.scan)
    print(f"可评估 {len(work)} 张卡，共 {sum(len(w['texts']) for w in work)} 个效果",
          flush=True)

    out = ROOT / f"bench_effect_{tag}.json"
    partial = ROOT / f"bench_effect_{tag}.partial.json"
    recs = []
    done = set()
    if partial.exists() and not a.no_resume:
        try:
            pd = json.loads(partial.read_text(encoding="utf-8"))
            if (pd.get("adapter") == a.adapter and pd.get("limit") == a.limit
                    and pd.get("scan") == a.scan):
                recs = pd.get("recs", [])
                done = {(r["id"], r["idx"]) for r in recs}
                print(f"恢复已有 {len(recs)} 个效果", flush=True)
        except Exception:
            recs = []
    if not a.no_resume and out.exists():
        try:
            od = json.loads(out.read_text(encoding="utf-8"))
            if (od.get("adapter") == a.adapter and od.get("n_effects") == sum(
                    len(w["texts"]) for w in work)):
                recs = od.get("recs", [])
                done = {(r["id"], r["idx"]) for r in recs}
                print(f"已有完整结果 {len(recs)} 个效果，跳过", flush=True)
        except Exception:
            pass

    tok, model = (None, None)
    if len(done) < sum(len(w["texts"]) for w in work):
        tok, model = load_model(ROOT / a.adapter)
    for w in work:
        for i, (t, ref) in enumerate(zip(w["texts"], w["blocks"]), 1):
            if (w["id"], i) in done:
                continue
            user = f"{w['ctx']}\n本效果（第 {i} 条）：{t}\n只输出这一段 Lua："
            out = re.sub(r"```[a-z]*\n?", "", gen(tok, model, user, a.max_new_tokens))
            m = CREATE.search(out)
            if m:
                start = out.rfind("\n", 0, m.start()) + 1
                reg = out.find("RegisterEffect", m.end())
                if reg > 0:
                    eol = out.find("\n", reg)
                    out = out[start:eol if eol > 0 else len(out)]
                else:
                    out = out[start:]
                # 模型常在 max_new_tokens 处被截断，补上 RegisterEffect(... 的右括号，
                # 否则语法检查会因为少了 ')' 被判 false（这不是模型写错）。
                if re.search(r"RegisterEffect\(\w*$", out):
                    out += ")"
            rec = {"id": w["id"], "name": w["name"], "idx": i, "text": t, "gen": out,
                   "syntax_ok": r3.syntax_ok(out), **compare_block(out, ref)}
            recs.append(rec)
            partial.write_text(json.dumps(
                {"tag": tag, "adapter": a.adapter, "limit": a.limit, "scan": a.scan,
                 "recs": recs}, ensure_ascii=False), encoding="utf-8")
            print(f"  {w['id']}[{i}] {rec['gen_type'] or '-'} -> {rec['ref_type'] or '-'}"
                  f"  code {rec['gen_code'] or '-'} -> {rec['ref_code'] or '-'}", flush=True)

    n = len(recs)
    keys = ("syntax_ok", "type_match", "code_match", "header_match", "cat_match")
    agg = {k: sum(1 for r in recs if r[k]) for k in keys}
    print(f"\n效果数 {n}，卡数 {len(work)}")
    if not n:
        print("没有可评估样本（试试加大 --scan）")
        return 1
    for k in keys:
        print(f"  {k}: {agg[k]}/{n} = {agg[k] / n:.1%}")
    out = ROOT / f"bench_effect_{tag}.json"
    out.write_text(json.dumps({"tag": tag, "adapter": a.adapter, "n_effects": n,
                               "limit": a.limit, "scan": a.scan,
                               "agg": agg, "recs": recs},
                              ensure_ascii=False, indent=2), encoding="utf-8")
    print("写入", out.name)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
