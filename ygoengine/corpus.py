"""卡片双语语料：从 zh-CN / ja-JP 两套 cdb 里切出中日对照的效果句与条件句。"""
from __future__ import annotations

import re
import sqlite3
from pathlib import Path

MK = "①②③④⑤⑥⑦⑧⑨⑩"
TRIG_CN = re.compile(r"(?:才能|可以)发动[。，,]?")
TRIG_JA = re.compile(r"発動できる[。，,]?")

ACTIONS = [
    ("加入手卡", r"加入(?:自己|对方|持有者)?手[卡牌]|检索|拿上手"),
    # 「这张卡（从手卡）特殊召唤」必须特召 handler，不能变成在场上任选一只怪兽
    ("自我特殊召唤", r"这张卡(?!不能|不会|无法)[^。；，]{0,12}特殊召唤"),
    ("特殊召唤", r"特殊召唤|特召|拉出来"),
    # 「进行1只怪兽的召唤」「把1只X怪兽召唤」「从手卡把1只怪兽召唤」= 官方 Duel.Summon（280+ 次）
    ("召唤", r"进行[^。；]{0,20}?的召唤|把[^。；]{0,16}?灵魂怪兽召唤|从[^。；]{0,6}把[^。；]{0,24}?怪兽召唤"),
    ("融合召唤", r"融合召唤"),
    # 「进行1只「X」连接怪兽的连接召唤」= 官方 Duel.LinkSummon（lua/repo 里 LinkSummon 近千次）
    ("连接召唤", r"进行[^。；]{0,16}?连接召唤|连接怪兽的连接召唤|把[^。；]{0,24}?连接召唤|作连接召唤|リンク召喚"),
    # 「进行…同调召唤」= 官方 Duel.SynchroSummon（SynchroSummon 在 repo 里 700+ 次）
    ("同调召唤", r"进行[^。；]{0,16}?同调召唤|同调怪兽的同调召唤|シンクロ召喚"),
    # 「表侧表示放置」= 官方 Duel.MoveToField（MoveToField 在 repo 里 2,000+ 次）
    ("放置", r"表侧表示放置|表侧表示放置到"),
    # 「这张卡移动到另1个没有使用的主要怪兽区」= 官方 Duel.MoveSequence / MoveToField
    ("区域移动", r"移动到[^。；]{0,12}(?:没有使用的主要怪兽区|另一个怪兽区域|其他主要怪兽区域|其他的主要怪兽区域)"),
    # 「作为这张卡的超量素材」= 官方 Duel.Overlay（XyzMaterial 相关 1,000+ 次）
    ("超量素材", r"作为[^。；]{0,12}?超量素材"),
    ("通常召唤", r"通常召唤|通召"),
    ("抽卡", r"抽\d*张|抽卡|抽一|抽1|抽[一两二三]张|抽[一两二三]"),
    ("破坏", r"破坏|炸"),
    ("无效", r"无效|康"),
    ("装备", r"当作装备卡|作为装备卡|装备给|当作装备|给[^。；，]{0,24}?装备|把这张卡装备(?!的)"),
    ("除外", r"除外(?!区域|状态|的)"),
    ("送去墓地", r"送[去入]墓地|送墓|堆墓"),
    ("解放", r"解放|祭品"),
    ("丢弃", r"丢弃|舍弃"),
    ("回到手卡", r"(?:回到|返回|弹回)(?:持有者)?手[卡牌]"),
    ("回到卡组", r"(?:回到|返回)(?:持有者)?卡组"),
    ("回到墓地", r"回到墓地|返回墓地"),
    ("盖放", r"盖放|盖到场上|里侧盖上"),
    # 官方脚本里「去除这张卡的1个超量素材」是 Duel.RemoveOverlayCard，此前没有动作词
    ("取除超量素材", r"(取除|去除)[^。；]{0,10}超量素材|超量素材[^。；]{0,10}(取除|去除)"),
    ("等级上升", r"等级上升|等级提高|等级变为|等级变成"),
    ("攻击力", r"攻击力"),
    ("守备力", r"守备力"),
    ("表示形式", r"表示形式|转攻|转守|变成[^。；]{0,6}(攻击|守备)表示"),
    # 「那只怪兽变成鸟兽族·炎属性」：官方是 EFFECT_CHANGE_RACE / EFFECT_CHANGE_ATTRIBUTE
    ("改变种族属性", r"变成[^。；]{0,10}(族|属性)"),
    ("控制权", r"控制权|牛过来|抢过来"),
    ("不能攻击", r"不能攻击|无法攻击"),
    ("不能发动", r"不能发动|无法发动"),
    ("直接攻击", r"直接攻击|直击"),
    ("回复", r"回复|基本分"),
    # 官方 1,450 个效果体带 CATEGORY_DAMAGE；此前动作词表里完全没有「伤害」
    ("伤害", r"给与[^。；，]{0,12}?伤害|造成[^。；，]{0,12}?伤害"),
]
ACTION_NAMES = [a for a, _ in ACTIONS]


def tag_actions(s: str) -> tuple[str, ...]:
    return tuple(a for a, pat in ACTIONS if re.search(pat, s))


def marker_positions(desc: str) -> list[int]:
    """① 只在行首、或后面紧跟「：」时才算效果分段标记。"""
    pos = []
    for m in re.finditer(rf"(?m)^[ \t]*([{MK}])|([{MK}])(?=：)", desc):
        pos.append(m.start(1) if m.group(1) else m.start(2))
    return sorted(set(pos))


def blocks(desc: str) -> list[tuple[str, str]]:
    idx = marker_positions(desc)
    out: list[tuple[str, str]] = []
    if not idx:
        return [("", desc.strip(" 　：:"))]
    if idx[0] > 0:
        out.append(("", desc[: idx[0]].strip(" 　：:")))
    for i, p in enumerate(idx):
        end = idx[i + 1] if i + 1 < len(idx) else len(desc)
        out.append((desc[p], desc[p + 1: end].strip(" 　：:")))
    return out


def sentences(text: str) -> list[str]:
    text = text.replace("\n", "").replace("\r", "")
    return [s.strip(" 　：:，,") for s in re.split(r"[。！]", text) if s.strip(" 　：:，,")]


def split_trigger(text: str, pat: re.Pattern) -> tuple[str | None, str]:
    m = pat.search(text)
    return (text[: m.end()].strip(), text[m.end():].strip()) if m else (None, text)


class Corpus:
    def __init__(self, effects: list[dict], triggers: list[dict]):
        self.effects = effects
        self.triggers = triggers

    @property
    def stats(self) -> dict:
        return {
            "cards": len({e["cid"] for e in self.effects}),
            "effect_pairs": len(self.effects),
            "trigger_pairs": len(self.triggers),
        }

    def filter_by_actions(self, actions: list[str]) -> list[dict]:
        want = set(actions)
        return [e for e in self.effects if want <= set(e["actions"])]


def _load_ja(path: Path) -> dict[int, str]:
    """日文源：.jsonl（每行 {id, text}）或 .cdb（texts 表）。"""
    if path.suffix.lower() in (".jsonl", ".json"):
        import json
        out: dict[int, str] = {}
        with open(path, encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                rec = json.loads(line)
                if rec.get("id") and rec.get("text"):
                    out[int(rec["id"])] = rec["text"]
        return out
    return dict(sqlite3.connect(f"file:{path}?mode=ro", uri=True).execute("select id, desc from texts"))


def load_bilingual(cdb_cn: Path | str | None = None, cdb_ja: Path | str | None = None,
                   meta_db: Path | str | None = None) -> Corpus:
    """meta_db 用标准库取卡名/类型/权重；两套 cdb 提供中日原文。"""
    root = Path(__file__).resolve().parents[1]
    import os
    cdb_cn = Path(cdb_cn or os.getenv("YGO_CDB_CN", root / "cards.cdb"))
    # 日文源优先级：命令行 > YGO_CDB_JA > Master Duel 数据(jsonl) > 传统 ja-JP cdb
    md_ja = root / "refs" / "ja-md.jsonl"
    cdb_ja = Path(cdb_ja or os.getenv("YGO_CDB_JA")
                  or (md_ja if md_ja.exists() else root / "refs" / "ja-JP-cards.cdb"))
    meta_db = Path(meta_db or os.getenv("YGO_META_DB", root / "ygo_cards_standard.db"))
    cn = dict(sqlite3.connect(f"file:{cdb_cn}?mode=ro", uri=True).execute("select id, desc from texts"))
    # 未随仓库附带日文源时优雅降级为空对照（可通过 YGO_CDB_JA 自备）
    ja = _load_ja(cdb_ja) if Path(cdb_ja).exists() else {}
    meta = {}
    con = sqlite3.connect(f"file:{meta_db}?mode=ro", uri=True)
    for cid, name, ttype, w, pack in con.execute(
            "select id, name, type_text, weight, pack_code from cards"):
        meta[cid] = (name, ttype, w or 40.0, pack)
    con.close()

    effects: list[dict] = []
    triggers: list[dict] = []
    for cid, cn_desc in cn.items():
        ja_desc = ja.get(cid)
        if not ja_desc or cid not in meta:
            continue
        name, ttype, weight, pack = meta[cid]
        if ttype.startswith("怪兽") and "通常" in ttype:
            continue
        bc, bj = blocks(cn_desc), blocks(ja_desc)
        if [x[0] for x in bc] != [x[0] for x in bj]:
            continue
        for (_, cn_blk), (_, ja_blk) in zip(bc, bj):
            cn_trig, cn_rest = split_trigger(cn_blk, TRIG_CN)
            ja_trig, ja_rest = split_trigger(ja_blk, TRIG_JA)
            if cn_trig and ja_trig and len(cn_trig) <= 40:
                triggers.append({"cn": cn_trig, "ja": ja_trig,
                                 "actions": tag_actions(cn_trig),
                                 "cid": cid, "name": name, "weight": weight, "pack": pack})
            sc, sj = sentences(cn_rest), sentences(ja_rest)
            if len(sc) != len(sj):
                continue
            for a, b in zip(sc, sj):
                if not (6 <= len(a) <= 45 and 4 <= len(b) <= 90):
                    continue
                if any(x in a for x in "●・") or any(x in b for x in "●・"):
                    continue
                effects.append({"cn": a, "ja": b, "actions": tag_actions(a),
                                "has_quote": "「" in a,
                                "pronoun": bool(re.search(r"那只|那个|那些", a)),
                                "num": re.search(r"(\d+|[一二两三四五六七八九十])\s*([张只枚个种])", a),
                                "cid": cid, "name": name, "weight": weight, "pack": pack})
    return Corpus(effects, triggers)
