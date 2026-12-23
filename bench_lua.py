"""模型直出 Lua 的对比评测。

round1: 纯提示词（无脚手架）
round2: 提示词 v2（按卡种给骨架、强制 SetCategory、给常量和时点表），语法失败自动重试一次

对比 lua/repo/c<id>.lua（真实脚本，c<id> 风格）与生成脚本（s,id 风格），只比结构。
"""
from __future__ import annotations

import argparse
import json
import random
import re
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

import lua_sandbox

V1_SYSTEM = """你是 ygopro 的 Lua 脚本作者。根据卡片的文字写 initial_effect。
只输出 Lua 代码，不要解释，不要 Markdown 代码块。
规则：
- 开头 local s,id=GetID()，然后 function s.initial_effect(c) ... end
- 每个效果 e=Effect.CreateEffect(c)，设置 SetCategory/SetType/SetCode/SetRange/SetCountLimit/SetTarget/SetOperation，最后 c:RegisterEffect(e)
- 起动效果 EFFECT_TYPE_IGNITION + EVENT_FREE_CHAIN + SetRange(LOCATION_MZONE)
- 通常魔法/陷阱 EFFECT_TYPE_ACTIVATE；陷阱加 SetRange(LOCATION_SZONE)
- 召唤成功触发用 EVENT_SPSUMMON_SUCCESS 或 EVENT_SUMMON_SUCCESS
- 只能使用真实存在的 Duel.* 与常量，不要编造函数名"""

V2_SYSTEM = """你是 ygopro 的 Lua 脚本作者。先把卡片种类和目标时点想清楚，再写 initial_effect。
只输出 Lua 代码，不要解释，不要 Markdown 代码块。必须严格按下面骨架：

local s,id=GetID()
function s.initial_effect(c)
	local e1=Effect.CreateEffect(c)
	e1:SetCategory(CATEGORY_XXX)              -- 必须是常量，多个用 +
	e1:SetType(EFFECT_TYPE_XXX)               -- 见下面的种类规则
	e1:SetCode(EVENT_XXX)                     -- 见下面的时点规则
	e1:SetRange(LOCATION_XXX)                 -- 起动/触发怪兽用 LOCATION_MZONE
	e1:SetCountLimit(1)                       -- 原文有「1回合1次/决斗中1次」才写
	e1:SetCondition(s.con1)                   -- 原文有发动条件才写
	e1:SetTarget(s.tg1)                       -- 有检索/破坏/除外等选对象的动作才写
	e1:SetOperation(s.op1)
	c:RegisterEffect(e1)
end
function s.tg1(e,tp,eg,ep,ev,re,r,rp,chk)
	if chk==0 then return Duel.IsExistingMatchingCard(aux.TRUE,tp,0,LOCATION_ONFIELD,1,nil) end
	Duel.SetOperationInfo(0,CATEGORY_XXX,nil,1,1-tp,LOCATION_ONFIELD)
end
function s.op1(e,tp,eg,ep,ev,re,r,rp)
	local g=Duel.GetMatchingGroup(aux.TRUE,tp,0,LOCATION_ONFIELD,nil)
	if #g>0 then Duel.Destroy(g,REASON_EFFECT) end
end

种类规则（必须遵守）：
- 通常魔法/永续魔法/装备魔法：EFFECT_TYPE_ACTIVATE，SetCode(EVENT_FREE_CHAIN)，不要 SetRange
- 速攻魔法：EFFECT_TYPE_QUICK_O，SetCode(EVENT_FREE_CHAIN)
- 通常陷阱/永续陷阱：EFFECT_TYPE_ACTIVATE + SetCode(EVENT_FREE_CHAIN) + SetRange(LOCATION_SZONE)
- 反击陷阱：EFFECT_TYPE_ACTIVATE + SetCode(时点) + SetRange(LOCATION_SZONE)
- 起动效果：EFFECT_TYPE_IGNITION，SetCode(EVENT_FREE_CHAIN)，SetRange(LOCATION_MZONE)
- 召唤/特殊召唤成功触发：EFFECT_TYPE_TRIGGER_O（无选择）或 EFFECT_TYPE_SINGLE+EFFECT_TYPE_TRIGGER_O（自身），SetCode 用 EVENT_SUMMON_SUCCESS / EVENT_SPSUMMON_SUCCESS
- 被攻击、攻击宣言：EFFECT_TYPE_TRIGGER_O + SetCode(EVENT_ATTACK_ANNOUNCE)
- 场上的永续效果：EFFECT_TYPE_CONTINUOUS + SetCode(EVENT_FREE_CHAIN)

时必须从这些常量里选：
CATEGORY_DESTROY, CATEGORY_TOHAND, CATEGORY_SEARCH, CATEGORY_DRAW, CATEGORY_SPECIAL_SUMMON,
CATEGORY_DISABLE, CATEGORY_NEGATE, CATEGORY_REMOVE, CATEGORY_TOGRAVE, CATEGORY_RELEASE,
CATEGORY_ATKCHANGE, CATEGORY_DEFCHANGE, CATEGORY_CONTROL, CATEGORY_DAMAGE, CATEGORY_RECOVER,
CATEGORY_TODECK, CATEGORY_POSITION, CATEGORY_MSET, CATEGORY_SSET, CATEGORY_FLIP, CATEGORY_EQUIP
只能使用真实存在的 Duel.*、aux.* 与以上常量，禁止编造函数名或常量名。"""

FEWSHOT = """示例输入：
卡名：示例龙  种类：效果怪兽  等级8  ATK3000 DEF2500
文字：这张卡特殊召唤成功时才能发动。对方场上1张卡破坏。
示例输出：
local s,id=GetID()
function s.initial_effect(c)
	local e1=Effect.CreateEffect(c)
	e1:SetCategory(CATEGORY_DESTROY)
	e1:SetType(EFFECT_TYPE_SINGLE+EFFECT_TYPE_TRIGGER_O)
	e1:SetCode(EVENT_SPSUMMON_SUCCESS)
	e1:SetTarget(s.tg1)
	e1:SetOperation(s.op1)
	c:RegisterEffect(e1)
end
function s.tg1(e,tp,eg,ep,ev,re,r,rp,chk)
	if chk==0 then return Duel.IsExistingMatchingCard(aux.TRUE,tp,0,LOCATION_ONFIELD,1,nil) end
	Duel.SetOperationInfo(0,CATEGORY_DESTROY,nil,1,1-tp,LOCATION_ONFIELD)
end
function s.op1(e,tp,eg,ep,ev,re,r,rp)
	local g=Duel.GetMatchingGroup(aux.TRUE,tp,0,LOCATION_ONFIELD,nil)
	if #g>0 then Duel.Destroy(g,REASON_EFFECT) end
end

示例输入：
卡名：示例魔法  种类：通常魔法
文字：自己从卡组抽2张卡。
示例输出：
local s,id=GetID()
function s.initial_effect(c)
	local e1=Effect.CreateEffect(c)
	e1:SetCategory(CATEGORY_DRAW)
	e1:SetType(EFFECT_TYPE_ACTIVATE)
	e1:SetCode(EVENT_FREE_CHAIN)
	e1:SetTarget(s.tg1)
	e1:SetOperation(s.op1)
	c:RegisterEffect(e1)
end
function s.tg1(e,tp,eg,ep,ev,re,r,rp,chk)
	if chk==0 then return Duel.IsPlayerCanDraw(tp,2) end
	Duel.SetOperationInfo(0,CATEGORY_DRAW,nil,0,tp,2)
end
function s.op1(e,tp,eg,ep,ev,re,r,rp)
	Duel.Draw(tp,2,REASON_EFFECT)
end
"""


def load_rows(limit: int, max_effects: int = 1) -> list[dict]:
    con = sqlite3.connect(str(ROOT / "lua_corpus.db"))
    stats = {cid: n for cid, n in con.execute("select id, n_effects from scripts")}
    con.close()
    con = sqlite3.connect(str(ROOT / "ygo_cards_standard.db"))
    rows = []
    for cid, name, desc, typ in con.execute(
        "select id, name, desc_norm, type_text from cards where desc_norm is not null and desc_norm != '' order by weight desc"
    ):
        n = stats.get(cid)
        if not n or n > max_effects or not (10 <= len(desc) <= 220):
            continue
        p = ROOT / "lua" / "repo" / f"c{cid}.lua"
        if not p.exists():
            continue
        ref = p.read_text(encoding="utf-8", errors="ignore")
        if "Effect.CreateEffect" not in ref:
            continue
        rows.append({"id": cid, "name": name, "desc": desc, "type": typ, "lua": ref})
    con.close()
    rows.sort(key=lambda r: len(r["desc"]))
    return rows[:limit]


def load_rows_random(limit: int, seed: int = 7) -> list[dict]:
    """从全部有脚本的卡里随机抽（按 id 排序后等距抽样，可复现）。"""
    import random
    con = sqlite3.connect(str(ROOT / "lua_corpus.db"))
    ids = [r[0] for r in con.execute("select card_id from effects group by card_id having count(*)>=1 order by card_id")]
    con.close()
    random.Random(seed).shuffle(ids)
    std = sqlite3.connect(str(ROOT / "ygo_cards_standard.db"))
    ja_con = sqlite3.connect(str(ROOT / "refs" / "ja-JP-cards.cdb"))
    rows = []
    for cid in ids:
        if len(rows) >= limit:
            break
        row = std.execute("select id,name,desc_norm,type_text from cards where id=?", (cid,)).fetchone()
        if not row:
            continue
        desc = (row[2] or "").strip()
        if not (8 <= len(desc) <= 300):
            continue
        p = ROOT / "lua" / "repo" / f"c{cid}.lua"
        if not p.exists():
            continue
        lua = p.read_text(encoding="utf-8", errors="ignore")
        if "Effect.CreateEffect" not in lua:
            continue
        ja = None
        try:
            ja = ja_con.execute("select name,desc from texts where id=?", (cid,)).fetchone()
        except Exception:
            ja = None
        rows.append({"id": cid, "name": row[1], "desc": desc, "type": row[3], "lua": lua,
                     "name_ja": ja[0] if ja else None, "desc_ja": (ja[1] or "").strip() if ja else ""})
    std.close()
    ja_con.close()
    return rows


def load_card(cid: int) -> dict | None:
    std = sqlite3.connect(str(ROOT / "ygo_cards_standard.db"))
    row = std.execute("select id,name,desc_norm,type_text from cards where id=?", (cid,)).fetchone()
    std.close()
    if not row:
        return None
    p = ROOT / "lua" / "repo" / f"c{cid}.lua"
    if not p.exists():
        return None
    ja = None
    try:
        con = sqlite3.connect(str(ROOT / "refs" / "ja-JP-cards.cdb"))
        ja = con.execute("select name,desc from texts where id=?", (cid,)).fetchone()
        con.close()
    except Exception:
        ja = None
    return {"id": cid, "name": row[1], "desc": (row[2] or "").strip(), "type": row[3],
            "lua": p.read_text(encoding="utf-8", errors="ignore"),
            "name_ja": ja[0] if ja else None, "desc_ja": (ja[1] or "").strip() if ja else ""}



def load_rows_multi(limit: int = 100, seed: int = 11) -> list[dict]:
    """采样：每个卡至少 2 个效果，怪兽/魔法/陷阱按 6:2:2 分层，跳过灵摆与衍生物。"""
    corpus = sqlite3.connect(str(ROOT / "lua_corpus.db"))
    multi = {r[0]: r[1] for r in corpus.execute(
        "select card_id, count(*) from effects group by card_id having count(*)>=2")}
    corpus.close()
    std = sqlite3.connect(str(ROOT / "ygo_cards_standard.db"))
    rows = std.execute("select id,name,desc_norm,type_text from cards").fetchall()
    std.close()

    buckets = {"monster": [], "spell": [], "trap": []}
    for cid, name, desc, ttype in rows:
        if cid not in multi:
            continue
        if not (ROOT / "lua" / "repo" / f"c{cid}.lua").exists():
            continue
        desc = (desc or "").strip()
        if not (10 <= len(desc) <= 280):
            continue
        t = ttype or ""
        if "灵摆" in t or "衍生物" in name:
            continue
        if "魔法" in t:
            buckets["spell"].append((cid, name, desc, t))
        elif "陷阱" in t:
            buckets["trap"].append((cid, name, desc, t))
        elif "怪兽" in t:
            buckets["monster"].append((cid, name, desc, t))

    rnd = random.Random(seed)
    quota = {"monster": int(limit * 0.6), "spell": int(limit * 0.2), "trap": limit}
    quota["trap"] = limit - quota["monster"] - quota["spell"]
    picked = []
    for key, q in quota.items():
        pool = buckets[key]
        rnd.shuffle(pool)
        picked.extend(pool[:q])
    out = []
    for cid, name, desc, ttype in picked:
        p = ROOT / "lua" / "repo" / f"c{cid}.lua"
        out.append({"id": cid, "name": name, "desc": desc, "type": ttype,
                    "lua": p.read_text(encoding="utf-8", errors="ignore")})
    return out[:limit]


def same_text_variants(cid: int) -> list[dict]:
    """同文本的其它卡（含自己）各自的效果签名，用于发现等价写法。"""
    std = sqlite3.connect(str(ROOT / "ygo_cards_standard.db"))
    row = std.execute("select desc_norm from cards where id=?", (cid,)).fetchone()
    if not row:
        std.close()
        return []
    same = [r[0] for r in std.execute("select id from cards where desc_norm=?", (row[0],))]
    std.close()
    corpus = sqlite3.connect(str(ROOT / "lua_corpus.db"))
    out = []
    for other in same:
        if other == cid:
            continue
        path = ROOT / "lua" / "repo" / f"c{other}.lua"
        if not path.exists():
            continue
        sig = fingerprint(path.read_text(encoding="utf-8", errors="ignore"))
        out.append({"id": other, "sig": sig})
    corpus.close()
    return out

def fingerprint(lua: str) -> dict:
    effects = []
    for m in re.finditer(r"Effect\.CreateEffect\([^)]*\)(.*?):RegisterEffect\(", lua, re.S):
        block = m.group(1)

        def grab(prop: str):
            mm = re.search(r":Set" + prop + r"\(([^)]*)\)", block)
            return mm.group(1).replace(" ", "") if mm else None

        effects.append({
            "type": grab("Type"), "code": grab("Code"), "category": grab("Category"),
            "range": grab("Range"), "limit": grab("CountLimit"),
        })
    calls = sorted(set(re.findall(r"\b((?:Duel|aux)\.[A-Za-z_]+)", lua)))
    return {"effects": effects, "calls": calls}


def is_support(e: dict) -> bool:
    """召唤手续/条件类内部效果：文本里没有，不能算作效果数量差异。"""
    t = (e.get("type") or "")
    return "SPSUMMON_PROC" in t or "SPSUMMON_CONDITION" in t


def compare(gen: str, ref: str) -> dict:
    g, r = fingerprint(gen), fingerprint(ref)
    ge = [e for e in g["effects"] if not is_support(e)]
    re_ = [e for e in r["effects"] if not is_support(e)]
    same_count = len(ge) == len(re_) and len(re_) > 0

    def same_one(a: dict, b: dict) -> bool:
        ta, tb = a["type"], b["type"]
        if ta != tb:
            # 允许挂载点差异：SINGLE 与 FIELD 互相视为同一种触发
            if not ({ta, tb} <= {"EFFECT_TYPE_SINGLE", "EFFECT_TYPE_FIELD"}
                    or {ta, tb} <= {"EFFECT_TYPE_SINGLE+EFFECT_TYPE_TRIGGER_O",
                                    "EFFECT_TYPE_FIELD+EFFECT_TYPE_TRIGGER_O"}):
                return False
        ca, cb = a["code"], b["code"]
        if cb is None:
            return True  # 真实脚本不写 SetCode（起动效果、装备等）时不比 code
        if cb == ca:
            return True
        if "EFFECT_TYPE_IGNITION" in tb and cb == "EVENT_FREE_CHAIN" and ca is None:
            return True
        return False

    same_attrs = same_count and all(same_one(a, b) for a, b in zip(ge, re_))

    def cat_ok(a: dict, b: dict) -> bool:
        if not (b["category"] or ""):
            return True  # 老式脚本经常完全不写 Category
        return (a["category"] or "") == (b["category"] or "")

    same_cat = same_count and all(cat_ok(a, b) for a, b in zip(ge, re_))
    gc, rc = set(g["calls"]), set(r["calls"])
    return {
        "count": (len(ge), len(re_)),
        "header_match": same_attrs,
        "category_match": same_cat,
        "call_overlap": round(len(gc & rc) / max(1, len(rc)), 3),
        "missing_calls": sorted(rc - gc)[:8],
        "extra_calls": sorted(gc - rc)[:8],
    }


def generate(llm, system: str, fewshot: str, row: dict, retry: bool) -> str:
    user = fewshot + f"\n实际输入：\n卡名：{row['name']}  种类：{row['type']}\n文字：{row['desc']}\n输出：\n"
    out = llm.create_chat_completion(
        messages=[{"role": "system", "content": system}, {"role": "user", "content": user}],
        temperature=0.0, max_tokens=700,
    )["choices"][0]["message"]["content"]
    code = re.sub(r"```[a-z]*\n?", "", out or "").strip()
    if retry and code:
        try:
            from luaparser import ast as lua_ast
            lua_ast.parse(code)
        except Exception:  # noqa: BLE001
            out2 = llm.create_chat_completion(
                messages=[
                    {"role": "system", "content": system},
                    {"role": "user", "content": user + "\n上一次输出有 Lua 语法错误，请修正后重新完整输出。"},
                    {"role": "assistant", "content": code},
                ],
                temperature=0.0, max_tokens=700,
            )["choices"][0]["message"]["content"]
            code2 = re.sub(r"```[a-z]*\n?", "", out2 or "").strip()
            if code2:
                code = code2
    return code


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=15)
    ap.add_argument("--round", type=int, default=2)
    ap.add_argument("--model", default=str(ROOT / "models" / "qwen2.5-1.5b-instruct-q4_k_m.gguf"))
    ap.add_argument("--out", default="")
    args = ap.parse_args()

    from llama_cpp import Llama
    llm = Llama(model_path=args.model, n_ctx=2048, n_threads=16, chat_format="chatml", verbose=False)

    system = V1_SYSTEM if args.round == 1 else V2_SYSTEM
    rows = load_rows(args.n)
    results = []
    for i, row in enumerate(rows, 1):
        try:
            code = generate(llm, system, FEWSHOT, row, retry=args.round >= 2)
        except Exception as exc:  # noqa: BLE001
            code = ""
            print(f"[{i}/{len(rows)}] {row['id']} 生成失败: {exc}")
        diff = compare(code, row["lua"])
        if code:
            try:
                from luaparser import ast as lua_ast
                lua_ast.parse(code)
                ok = True
            except Exception:  # noqa: BLE001
                ok = False
        else:
            ok = False
        sandbox = lua_sandbox.check(code) if code else ["空输出"]
        result = {
            "id": row["id"], "name": row["name"], "desc": row["desc"], "type": row["type"],
            "generated": code, "lua_ok": ok, "sandbox_ok": not sandbox, "sandbox_issues": sandbox,
            **diff,
        }
        results.append(result)
        print(f"[{i}/{len(rows)}] {row['id']} {row['name']}: 效果 {diff['count']} 头匹配={diff['header_match']} "
              f"Category={diff['category_match']} 调用重合={diff['call_overlap']} 语法={ok} 沙盒={not sandbox}")

    n = len(results)
    report = {
        "round": args.round,
        "total": n,
        "syntax_ok": sum(1 for r in results if r["lua_ok"]),
        "sandbox_ok": sum(1 for r in results if r["sandbox_ok"]),
        "header_match": sum(1 for r in results if r["header_match"]),
        "category_match": sum(1 for r in results if r["category_match"]),
        "count_match": sum(1 for r in results if r["count"][0] == r["count"][1]),
        "avg_call_overlap": round(sum(r["call_overlap"] for r in results) / max(1, n), 3),
        "results": results,
    }
    out = args.out or f"bench_round{args.round}.json"
    Path(out).write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({k: v for k, v in report.items() if k != "results"}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
