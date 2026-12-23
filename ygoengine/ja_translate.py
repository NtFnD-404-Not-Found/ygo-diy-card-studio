# -*- coding: utf-8 -*-
"""按段检索官方日文。

① 页「标准化文本」只做规则改写、不动原文，但卡片要输出日文对照。日文不走生成模型
（1.5B 直译质量不可用，实测会把「向对手出示手卡」译成「对方の手札に示すことが可能」），
改为：把中文按 ①②③ 切段，在官方语料里找中文最相近的效果段，取它的官方日文段；
整段匹配不上时再按句子逐句匹配后拼接。

命中率取决于文本与官方文案的距离：官方语体改写过的文本命中率高，纯 DIY 口语命中率低，
未命中的段留空由界面提示人工校对。
"""
from __future__ import annotations

import re

from .corpus import blocks, sentences

# 常见的卡名限制句（① 页输入里出现频率最高），官方日文固定
_HEAD_JA = {
    "这个卡名的①②③的效果1回合各能使用1次。": "このカード名の①②③の効果はそれぞれ１ターンに１度しか使用できない。",
    "这个卡名的①②的效果1回合各能使用1次。": "このカード名の①②の効果はそれぞれ１ターンに１度しか使用できない。",
    "这个卡名的①的效果1回合各能使用1次。": "このカード名の①の効果は１ターンに１度しか使用できない。",
    "这个卡名的①的效果1回合仅可使用1次。": "このカード名の①の効果は１ターンに１度しか使用できない。",
    "这个卡名的②的效果1回合各能使用1次。": "このカード名の②の効果は１ターンに１度しか使用できない。",
}

_CLEAN = re.compile(r"[，。、；：\s（）()「」“”\"'・]")
_FRAG = re.compile(r"[。！，,]")


def _fragments(text: str) -> list[str]:
    out = []
    for part in _FRAG.split(text):
        part = part.strip(" 　：:")
        if len(part) >= 4:
            out.append(part)
    return out


def _grams(s: str) -> set[str]:
    s = _CLEAN.sub("", s)
    if len(s) <= 3:
        return {s} if s else set()
    return {s[i:i + 3] for i in range(len(s) - 2)}


_CACHE: dict[int, list[tuple[set[str], dict]]] = {}


def _index(corpus) -> list[tuple[set[str], dict]]:
    key = id(corpus)
    hit = _CACHE.get(key)
    if hit is not None:
        return hit
    rows = [(_grams(cl["cn"]), cl) for cl in corpus.effects]
    _CACHE[key] = rows
    return rows


def _pick_ja(ja_blocks: list[tuple[str, str]], marker: str) -> str:
    if marker:
        for m, body in ja_blocks:
            if m == marker:
                return body
        # 官方日文只有一段（无 ①② 标记）时，这段就是该效果本身
        return ja_blocks[0][1] if len(ja_blocks) == 1 else ""
    return ja_blocks[0][1] if len(ja_blocks) == 1 else ""


def _best(text: str, rows) -> tuple[dict | None, float]:
    q = _grams(text)
    best, best_s = None, 0.0
    for g, cl in rows:
        inter = len(q & g)
        if not inter:
            continue
        s = inter / max(1, len(q | g))
        if s > best_s:
            best, best_s = cl, s
    return best, best_s


def _match_block(text: str, rows, min_score: float, marker: str = "") -> str:
    best, score = _best(text, rows)
    if best is None or score < min_score:
        return ""
    return _pick_ja(blocks(best["ja"]), marker)


def _match_block_or_sentences(text: str, rows, min_score: float, marker: str = "") -> str:
    ja = _match_block(text, rows, min_score, marker)
    if ja:
        return ja
    parts, seen = [], set()
    frag_min = max(min_score, 0.60)    # 短片段更严，避免「破坏」错配成「召唤」这类误命中
    for sent in list(sentences(text)) + _fragments(text):
        ja = _match_block(sent, rows, frag_min)
        ja = ja.strip()
        if ja and ja not in seen:
            seen.add(ja)
            parts.append(ja if ja.endswith(("。", "！")) else ja + "。")
    return "".join(parts)


def translate(text: str, corpus, min_score: float = 0.45) -> dict:
    """返回 {"text": 拼好的日文, "matched": 命中段数, "total": 总段数}。"""
    cn_blocks = blocks(text)
    rows = _index(corpus)
    out: list[str] = []
    matched = 0
    total = 0
    for marker, body in cn_blocks:
        if not body:
            continue
        total += 1
        if not marker:
            fixed = _HEAD_JA.get(body + "。") or _HEAD_JA.get(body)
            if fixed:
                out.append(fixed)
                matched += 1
                continue
        ja_body = _match_block_or_sentences(body, rows, min_score, marker)
        if ja_body and not ja_body.endswith(("。", "！")):
            ja_body += "。"
        if ja_body:
            matched += 1
            out.append(f"{marker}：{ja_body}" if marker else ja_body)
        elif marker:
            out.append(f"{marker}：")
        else:
            out.append("")
    return {"text": "\n".join(x for x in out if x), "matched": matched, "total": total}
