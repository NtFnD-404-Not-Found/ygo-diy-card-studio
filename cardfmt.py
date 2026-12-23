"""DIY 卡片文本：规范化 + 按印卡器模板导出。

用法：
  python cardfmt.py card6_input.txt --plain     # 纯规范化文本
  python cardfmt.py card6_input.txt --export    # 印卡器模板
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

import rules21
import textsim

CONNECT = ("场合", "时", "回合", "存在", "的")
ATTRS = {"光", "暗", "水", "炎", "地", "风", "神"}
NUM = r"^[\u2460-\u2469]"


def join_group(lines):
    """把同一效果内的多行合并成句子：才能发动处断句，其余用逗号接上。"""
    parts = []
    buf = ""
    for raw in lines:
        body = rules21.apply(raw).rstrip("。")
        buf = (buf.rstrip("，。") + "，" + body) if buf else body
        if body.endswith("才能发动"):
            parts.append(buf.rstrip("，") + "。")
            buf = ""
        elif body.endswith(CONNECT):
            continue
        else:
            parts.append(buf.rstrip("，") + "。")
            buf = ""
    if buf:
        parts.append(buf.rstrip("，") + "。")
    return parts


def groups(body):
    """按 ①②③ 切组；编号前的行单独成组。"""
    out, cur = [], []
    for line in body:
        if (re.match(NUM, line) or line.startswith("这个卡名的")) and cur:
            out.append(cur)
            cur = []
        cur.append(line)
    if cur:
        out.append(cur)
    return out


def parse_header(line: str):
    t = rules21.apply(line).rstrip("。")
    words = re.split(r"\s+", t.strip())
    level = attr = race = atk = dfn = ""
    for w in words:
        if re.fullmatch(r"[0-9]+星", w):
            level = w[:-1]
        elif w in ATTRS:
            attr = w
        elif w.endswith("族"):
            race = w
        elif re.fullmatch(r"\d+/\d+", w):
            atk, dfn = w.split("/")
    return level, attr, race, atk, dfn


def merge_limits(lines):
    """相邻的「这个卡名的…」次数限制行合并成一句。"""
    out = []
    for line in lines:
        if out and out[-1].startswith("这个卡名的") and line.startswith("这个卡名的"):
            out[-1] = out[-1].rstrip("。") + "，" + line[len("这个卡名的"):]
        else:
            out.append(line)
    return out


CIRCLED = "①②③④⑤⑥⑦⑧⑨⑩"

LIMIT = textsim.LIMIT
TARGET = textsim.TARGET


def fit_body(lines, limit=LIMIT, target=TARGET):
    """正文超过 200 字时按语料同义写法压缩；压不下来就原样返回并提示。"""
    text = "\n".join(lines)
    n = textsim.count_chars(text)
    if n <= limit:
        return lines
    new, applied, over = textsim.fit(text, limit, target)
    if over:
        print(f"[字数] 正文 {n} 字，超过 {limit} 字上限且无法自动压缩，输出未压缩文本",
              file=sys.stderr)
        return lines
    print(f"[字数] 正文 {n} 字 → {textsim.count_chars(new)} 字（压缩规则：{'/'.join(applied)}）",
          file=sys.stderr)
    return new.split("\n")


def renumber_procedure(effects):
    """召唤手续占 ① 时，后面的效果整体顺延一位（原①→②…）。"""
    if not effects or effects[0][0] != "①":
        return effects
    out = [effects[0]]
    for marker, text in effects[1:]:
        idx = CIRCLED.find(marker)
        out.append((CIRCLED[idx + 1] if idx + 1 < len(CIRCLED) else marker, text))
    return out


def export(text: str, limit: int = LIMIT, target: int = TARGET) -> str:
    lines = [l.strip() for l in text.splitlines() if l.strip()]
    if not lines:
        return ""
    name = lines[0]
    body = lines[1:]
    header = None
    if body and re.search(r"\d+/\d+", body[-1]):
        header = body.pop()
    level, attr, race, atk, dfn = parse_header(header) if header else ("", "", "", "", "")

    outer, general, effects = [], [], []
    for group in groups(body):
        head = group[0]
        if re.match(NUM, head):
            head_body = re.sub(r"^[\u2460-\u2469]\s*[：:]?\s*", "", head)
            parts = join_group([head_body] + group[1:])
            effects.append((head[0], "".join(parts)))
        elif head.startswith("这个卡名的"):
            general.extend(join_group(group))
        else:
            outer.extend(join_group(group))

    # 召唤手续被写成 ① 时，原有效果整体顺延
    if any("①的方法的特殊召唤" in g for g in general):
        effects = renumber_procedure(effects)
        # 手续本身不是「效果」，从总述里去掉（保留 ②③…）
        general = [g for g in general if "①的方法的特殊召唤" in g or "效果1回合" in g]

    body_lines = list(outer) + merge_limits(general) + [marker + "：" + b for marker, b in effects]
    body_lines = fit_body(body_lines, limit, target)

    out = [f"{name}|{attr or '?'}"]
    out.append(f"{level}|{atk}/{dfn}" if level else "?|?/?")
    out.append(f"【{race or '?'}/效果】")
    out.extend(body_lines)
    return "\n".join(out)


if __name__ == "__main__":
    path = Path(sys.argv[1] if len(sys.argv) > 1 else "card6_input.txt")
    text = path.read_text(encoding="utf-8")
    lines = [l.strip() for l in text.splitlines() if l.strip()]
    if "--export" in sys.argv:
        print(export(text))
    else:
        print(lines[0])
        print()
        print("\n".join(merge_limits(join_group(lines[1:-1]))))







