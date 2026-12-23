"""拼装：把槽位映射到中日对照原句，只替换数量/种族/属性，套成标准卡面。"""
from __future__ import annotations

import re

from .corpus import Corpus
from .rules import (ATTR_CN2JA, ATTR_JA_RE, ATTR_RE, KIND_CN, KIND_CN2JA, NON_MONSTER,
                    NUM_CN, RACE_CN2JA, RACE_JA_RE, RACE_RE, cn2int)

FW = str.maketrans("0123456789", "０１２３４５６７８９")
MK = "①②③④⑤⑥⑦⑧⑨⑩"


def bigrams(s: str) -> set[str]:
    s = re.sub(r"[\s，。、：；,」『』]", "", s)
    return {s[i:i + 2] for i in range(len(s) - 1)} or {s}


def similarity(a: str, b: str) -> float:
    A, B = bigrams(a), bigrams(b)
    return len(A & B) / len(A | B) if A and B else 0.0


def score_effect(cl: dict, step: dict) -> float:
    acts = set(step["actions"])
    if not acts <= set(cl["actions"]):
        return -99.0
    s = 3.0
    if step["count"] and cl["num"]:
        s += 2.0 if cn2int(cl["num"].group(1)) == step["count"] else -0.5
    if step["targets"]:
        s += 1.2 * sum(t in cl["cn"] for t in step["targets"]) / len(step["targets"])
    if cl["pronoun"]:
        s += 0.8 if step.get("coref") else -1.2
    if "这张卡" not in step["targets"] and cl["cn"].startswith("这张卡"):
        s -= 1.5
    s += 1.2 * (cl["weight"] / 100.0)
    if "攻击" in step.get("raw", "") and "攻撃" in cl["ja"]:
        s += 1.3
    s += 1.2 * similarity(step.get("raw", ""), cl["cn"])
    extra = set(cl["actions"]) - acts          # 句子里还带了别的动作，通常是不相干的长句
    s -= 0.7 * len(extra)
    s -= 1.5 if cl["has_quote"] else 0
    s -= 0.045 * len(cl["cn"])
    return s


def pick_effect(step: dict, pool: list[dict], used: set[int]) -> tuple[dict | None, float]:
    scored = [(score_effect(c, step), c) for c in pool]
    scored = [(v, c) for v, c in scored if v > -50 and id(c) not in used]
    if not scored:
        return None, 0.0
    scored.sort(key=lambda x: -x[0])
    return scored[0][1], scored[0][0]


def trigger_candidates(timing: str, triggers: list[dict]) -> list[tuple[float, bool, dict]]:
    t = timing.strip()
    if not re.match(r"(这张卡|自己|对方)", t):
        t = "这张卡" + t
    probe = t.rstrip("时场合").rstrip("的")
    core = re.search(r"(特殊召唤成功|召唤成功|攻击宣言|被攻击|攻击|被破坏|破坏|被送去墓地|"
                     r"送去墓地|被除外|除外|反转|发动|被解放|解放|特殊召唤|召唤)", probe)
    subj = "对方" if t.startswith("对方") else ("这张卡" if t.startswith("这张卡") else "自己")
    out = []
    for tg in triggers:
        if len(tg["cn"]) > 32:
            continue
        sim = similarity(probe, tg["cn"])
        if "的场合" in tg["cn"]:
            sim += 0.12
        if subj == "对方" and re.match(r"(这张卡|自分|自己)", tg["cn"]):
            sim -= 0.35
        if subj != "对方" and tg["cn"].startswith("对方"):
            sim -= 0.35
        for cost in ("丢弃", "舍弃", "解放", "支付", "失去", "送去墓地", "除外"):
            if cost in tg["cn"]:
                sim -= 0.5
        for narrow in ("伤害计算", "伤害步骤", "战斗阶段", "伤害"):
            if narrow in tg["cn"]:
                sim -= 0.45
        sim -= 0.02 * len(tg["cn"])
        out.append((sim, core is None or core.group(1).replace("被", "") in tg["cn"], tg))
    out.sort(key=lambda x: -x[0])
    return out


def build_trigger(timing: str, triggers: list[dict]) -> tuple[str | None, str | None, dict | None, bool]:
    cands = trigger_candidates(timing, triggers)
    if not cands:
        t = timing if timing.endswith("场合") else timing.rstrip("时") + "的场合"
        if not re.match(r"(这张卡|自己|对方)", t):
            t = "这张卡" + t
        return t + "才能发动。", None, None, True
    sim, _, tg = cands[0]
    return tg["cn"], tg["ja"], tg, sim < 0.10


def adapt(cn: str, ja: str, step: dict) -> tuple[str, str, list[str]]:
    notes = []
    if step.get("count"):
        m = re.search(NUM_CN, cn)
        if m and cn2int(m.group(1)) != step["count"]:
            n = step["count"]
            cn = cn.replace(m.group(0), f"{n}{m.group(2)}", 1)
            ja = re.sub(r"([0-9０-９]+)([枚体個種])",
                        lambda x: f"{str(n).translate(FW)}{x.group(2)}", ja, count=1)
            notes.append(f"数量 {m.group(0)}→{n}{m.group(2)}")
    if step.get("race"):
        m = re.search(RACE_RE, cn)
        if m and m.group(1) != step["race"]:
            cn = cn.replace(m.group(0), step["race"] + "族", 1)
            mj = re.search(RACE_JA_RE, ja)
            if mj:
                ja = ja.replace(mj.group(0), RACE_CN2JA[step["race"]] + "族", 1)
            notes.append(f"种族 {m.group(1)}族→{step['race']}族")
    if step.get("attr"):
        m = re.search(ATTR_RE, cn)
        if m and m.group(1) != step["attr"]:
            cn = cn.replace(m.group(0), step["attr"] + "属性", 1)
            mj = re.search(ATTR_JA_RE, ja)
            if mj:
                ja = ja.replace(mj.group(0), ATTR_CN2JA[step["attr"]] + "属性", 1)
            notes.append(f"属性 {m.group(1)}属性→{step['attr']}属性")
    return cn, ja, notes


def frame_cn(name, kind, attr, race, level, atk, dfn, body) -> str:
    if kind in NON_MONSTER:
        return f"【卡名】{name}\n【种类】{KIND_CN[kind]}\n【效果】\n{body}"
    return (f"【卡名】{name}\n"
            f"【种类】{KIND_CN.get(kind, kind + '怪兽')}　【属性】{attr}　【种族】{race}族　【等级】{level}\n"
            f"【ATK】{atk}　【DEF】{dfn}\n"
            f"【效果】\n{body}")


def frame_ja(name, kind, attr, race, level, atk, dfn, body) -> str:
    if kind in NON_MONSTER:
        return f"【カード名】{name}\n【種類】{KIND_CN2JA[kind]}\n【効果】\n{body}"
    return (f"【カード名】{name}\n"
            f"【種類】{KIND_CN2JA.get(kind, '効果モンスター')}　【属性】{ATTR_CN2JA.get(attr, attr)}属性　"
            f"【種族】{RACE_CN2JA.get(race, race)}族　【レベル】{level}\n"
            f"【ATK】{atk}　【DEF】{dfn}\n"
            f"【効果】\n{body}")


DEFAULT_CARD = {"name": "未命名DIY卡", "name_ja": None, "kind": "效果", "attr": "光",
                "race": "龙", "level": "8", "atk": "3000", "def": "2500"}


def generate(query: str, corpus: Corpus, card: dict | None = None,
             slots: list[dict] | None = None) -> dict:
    card = {**DEFAULT_CARD, **(card or {})}
    effects = slots if slots else []
    used: set[int] = set()
    items, sources = [], []

    for idx, eff in enumerate(effects[:3], 1):
        if eff.get("timing"):
            tcn, tja, tsrc, low = build_trigger(eff["timing"], corpus.triggers)
            if not tja:
                tja = "（日文条件句未在库中命中）"
            if not tcn.endswith(("。", "！")):
                tcn += "。"
            if tja and not tja.endswith(("。", "！")):
                tja += "。"
        elif card["kind"] in NON_MONSTER:
            tcn, tja, tsrc = "", "", None
        else:
            tcn, tja, tsrc = "自己主要阶段才能发动。", "自分メインフェイズに発動できる。", None

        cn_parts, ja_parts, steps_meta = [], [], []
        for j, step in enumerate(eff["steps"]):
            cl, sc = pick_effect(step, corpus.effects, used)
            if not cl:
                cn_parts.append(step.get("raw", "") + "。")
                ja_parts.append("")
                steps_meta.append({"cn": step.get("raw", ""), "source": None})
                continue
            used.add(id(cl))
            cn_t, ja_t, notes = adapt(cl["cn"], cl["ja"], step)
            cn_t = re.sub(r"^(那之后|之后|然后|接着)[，,、]?", "", cn_t)
            ja_t = ja_t.replace("\n", "").replace("\r", "")
            ja_t = re.sub(r"^(その後|それから|そして)[、,]?", "", ja_t)
            pcn = "" if j == 0 else "那之后，"
            pja = "" if j == 0 else "その後、"
            cn_parts.append(f"{pcn}{cn_t}。")
            ja_parts.append(f"{pja}{ja_t}。")
            steps_meta.append({"cn": pcn + cn_t, "ja": pja + ja_t,
                               "source": {"name": cl["name"], "id": cl["cid"],
                                          "pack": cl["pack"], "weight": cl["weight"]},
                               "score": round(sc, 2), "adaptations": notes})

        items.append({"n": idx, "tcn": tcn, "tja": tja, "tsrc": tsrc,
                      "cn": "".join(cn_parts), "ja": "".join(ja_parts), "steps": steps_meta})
        sources.append({"effect": idx, "trigger_source": tsrc and tsrc["name"], "steps": steps_meta})

    multi = len(items) >= 2
    num = "①②③"[: len(items)]
    head_cn = f"这个卡名的{num}的效果1回合各能使用1次。" if multi else ""
    head_ja = f"このカード名の{num}の効果はそれぞれ１ターンに１度しか使用できない。" if multi else ""
    body_cn = head_cn
    body_ja = head_ja
    for it in items:
        c = f"{MK[it['n']-1]}：{it['tcn']}{it['cn']}" if multi else f"{it['tcn']}{it['cn']}"
        j = f"{MK[it['n']-1]}：{it['tja']}{it['ja']}" if multi else f"{it['tja']}{it['ja']}"
        body_cn += ("\n" if body_cn else "") + c
        body_ja += ("\n" if body_ja else "") + j

    return {
        "query": query,
        "card_cn": frame_cn(card["name"], card["kind"], card["attr"], card["race"],
                            card["level"], card["atk"], card["def"], body_cn),
        "card_ja": frame_ja(card.get("name_ja") or card["name"], card["kind"], card["attr"],
                            card["race"], card["level"], card["atk"], card["def"], body_ja),
        "text_cn": body_cn, "text_ja": body_ja,
        "effects": items, "sources": sources,
    }
