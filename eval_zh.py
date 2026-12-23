"""日文效果文本 → 中文（官方风格）评测。

训练集：`lora_data/zh_style.jsonl`（system：你是游戏王卡片文本译者…）
这里取**训练集里没出现过的卡**做留出集，比较生成中文与官方 `desc_zh`：

  syntax/术语都不算"对"，只算字符级相似度 + 官方术语召回 + 长度比。

用法：
  .\\.venv\\Scripts\\python.exe eval_zh.py --adapter lora_15b_zh_v1 --tag zh1 --limit 20
"""
from __future__ import annotations

import argparse
import json
import re
import sqlite3
from difflib import SequenceMatcher
from pathlib import Path

import torch
from peft import PeftModel
from transformers import AutoModelForCausalLM, AutoTokenizer

ROOT = Path(__file__).resolve().parent
BASE = ROOT / "models" / "Qwen2.5-1.5B-Instruct"
SYS = "你是游戏王卡片文本译者。把日文效果文本译成官方中文（zh-CN 风格），保留 ①②③ 编号与全部术语。"

# 官方中文里固定出现的术语：召回率高说明翻译没跑偏
TERMS = [
    "这个卡名的", "效果1回合", "才能发动", "可以发动", "的场合", "时才能",
    "特殊召唤", "通常召唤", "加入手卡", "送去墓地", "除外", "破坏",
    "对方", "自己", "场上", "墓地", "卡组", "手卡", "怪兽", "魔法", "陷阱",
    "取对象", "为对象", "攻击力", "守备力", "基本分", "回合", "阶段",
]

_PUNCT = re.compile(r"[\s\u3000]+")

# 语料里混着两套官方译法：简体 OCG（对方/这张卡/卡组/·）与繁体 TCG 参考译法
# （对手/此卡/牌组/・）。比对前统一到简体 OCG 这一套，否则相似度会被译名差异吃掉。
_STYLE = [
    ("对手", "对方"), ("此卡", "这张卡"), ("此卡名", "这张卡名"), ("牌组", "卡组"),
    ("・", "·"), ("“", "「"), ("”", "」"), ("﹒", "·"), ("・", "·"),
    ("仅可各选择1次", "各能使用1次"), ("可选择", "可以选"),
]


def norm(s: str) -> str:
    for a, b in _STYLE:
        s = s.replace(a, b)
    s = s.replace("，", ",").replace("。", ".").replace("、", ",")
    s = s.replace("：", ":").replace("；", ";").replace("！", "!").replace("？", "?")
    s = s.replace("（", "(").replace("）", ")").replace("「", "[").replace("」", "]")
    return _PUNCT.sub("", s)


def load_holdout(limit: int) -> list[dict]:
    used: set[str] = set()
    p = ROOT / "lora_data" / "zh_style.jsonl"
    for line in p.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        it = json.loads(line)
        for m in it["messages"]:
            if m["role"] == "user":
                used.add(norm(m["content"])[:60])
                break
    con = sqlite3.connect(ROOT / "corpus_v2.db")
    con.row_factory = sqlite3.Row
    rows = con.execute(
        "select id, name_zh, desc_zh, desc_ja, weight from cards "
        "where coalesce(desc_ja,'') != '' and coalesce(desc_zh,'') != '' "
        "order by weight desc"
    ).fetchall()
    out = []
    for r in rows:
        ja = norm(r["desc_ja"])
        if ja[:60] in used:
            continue
        out.append(dict(r))
        if len(out) >= limit:
            break
    return out


def gen(tok, model, user: str, max_new_tokens: int) -> str:
    msgs = [{"role": "system", "content": SYS}, {"role": "user", "content": user}]
    text = tok.apply_chat_template(msgs, tokenize=False, add_generation_prompt=True)
    ids = tok(text, return_tensors="pt").to(model.device)
    with torch.no_grad():
        out = model.generate(
            **ids, max_new_tokens=max_new_tokens, do_sample=False,
            pad_token_id=tok.pad_token_id or tok.eos_token_id,
        )
    res = tok.decode(out[0][ids["input_ids"].shape[1]:], skip_special_tokens=True)
    return re.sub(r"^[\s\S]*?<\|im_start\|>assistant\s*", "", res).strip()


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--adapter", default="", help="留空配合 --base-only 只用基座模型")
    ap.add_argument("--base-only", action="store_true", help="不用 adapter，测基座模型的下限")
    ap.add_argument("--tag", default="zh")
    ap.add_argument("--limit", type=int, default=20)
    ap.add_argument("--max-new-tokens", type=int, default=512)
    ap.add_argument("--dry-run", action="store_true", help="只列留出集，不加载模型")
    ap.add_argument("--recompute", default="", help="用当前 norm 重新给已存的 bench_zh_*.json 打分")
    a = ap.parse_args()

    if a.recompute:
        p = ROOT / a.recompute
        d = json.loads(p.read_text(encoding="utf-8"))
        sims, lens, recs = [], [], []
        for r in d["recs"]:
            sim = SequenceMatcher(None, norm(r["gen"]), norm(r["ref"])).ratio()
            hit = sum(1 for t in TERMS if t in r["gen"])
            lr = (len(norm(r["gen"])) / len(norm(r["ref"]))) if norm(r["ref"]) else 0.0
            r.update(sim=round(sim, 4), len_ratio=round(lr, 3),
                     term_recall=round(hit / len(TERMS), 3))
            sims.append(sim); lens.append(lr); recs.append(r)
        n = len(recs) or 1
        d["agg"] = dict(n=len(recs), sim=round(sum(sims) / n, 4),
                        len_ratio=round(sum(lens) / n, 4),
                        term_recall=round(sum(r["term_recall"] for r in recs) / n, 4),
                        exact=sum(1 for r in recs if norm(r["gen"]) == norm(r["ref"])))
        p.write_text(json.dumps(d, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"{p.name}: n={d['agg']['n']} sim={d['agg']['sim']:.1%} "
              f"len={d['agg']['len_ratio']:.2f} term={d['agg']['term_recall']:.1%}")
        return 0

    cards = load_holdout(a.limit)
    print(f"留出集 {len(cards)} 张（训练集里没出现过的）")
    if a.dry_run:
        for c in cards[:10]:
            print(c["id"], c["name_zh"], len(c["desc_ja"]), len(c["desc_zh"]))
        return 0

    tok = AutoTokenizer.from_pretrained(BASE, trust_remote_code=True)
    if tok.pad_token is None:
        tok.pad_token = tok.eos_token
    base = AutoModelForCausalLM.from_pretrained(
        BASE, torch_dtype=torch.bfloat16, device_map={"": 0}, trust_remote_code=True)
    model = PeftModel.from_pretrained(base, ROOT / a.adapter) if a.adapter else base
    model.eval()

    recs, sims, lens, recalls, exact = [], [], [], [], 0
    for i, c in enumerate(cards, 1):
        out = gen(tok, model, c["desc_ja"], a.max_new_tokens)
        ref = c["desc_zh"]
        sim = SequenceMatcher(None, norm(out), norm(ref)).ratio()
        hit = sum(1 for t in TERMS if t in out)
        rec = hit / len(TERMS)
        lr = (len(norm(out)) / len(norm(ref))) if norm(ref) else 0.0
        sims.append(sim); lens.append(lr); recalls.append(rec)
        if norm(out) == norm(ref):
            exact += 1
        recs.append(dict(id=c["id"], name=c["name_zh"], gen=out, ref=ref,
                         sim=round(sim, 4), len_ratio=round(lr, 3), term_recall=round(rec, 3)))
        print(f"[{i}/{len(cards)}] {c['id']} {c['name_zh']}  sim={sim:.3f}  len={lr:.2f}  term={rec:.2f}")

    n = len(recs) or 1
    agg = dict(n=len(recs), sim=round(sum(sims) / n, 4), len_ratio=round(sum(lens) / n, 4),
               term_recall=round(sum(recalls) / n, 4), exact=exact)
    print(f"\n样本 {agg['n']}，字符相似度 {agg['sim']:.1%}，长度比 {agg['len_ratio']:.2f}，"
          f"术语召回 {agg['term_recall']:.1%}，完全一致 {exact}/{agg['n']}")
    path = ROOT / f"bench_zh_{a.tag}.json"
    path.write_text(json.dumps(dict(tag=a.tag, adapter=a.adapter, agg=agg, recs=recs),
                               ensure_ascii=False, indent=2), encoding="utf-8")
    print("写入", path.name)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
