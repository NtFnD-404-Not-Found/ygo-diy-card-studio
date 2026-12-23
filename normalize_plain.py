"""把 DIY 卡片文本规范化（保持分行与编号），输出纯文本。

用法：
  python normalize_plain.py card6_input.txt
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

import rules21

CONNECT = ("场合", "时", "回合", "存在", "的")


def normalize(text: str) -> str:
    lines = [l.strip() for l in text.splitlines() if l.strip()]
    if not lines:
        return ""
    out = [lines[0], ""]
    buf = ""
    for line in lines[1:]:
        m = re.match(r"^[\u2460-\u2469]\s*[：:]?\s*(.+)$", line)
        prefix = ""
        if m:
            prefix, line = line[0] + "：", m.group(1)
        if not m and re.search(r"(族|属性|ATK)\s*\S*\s*\d|^[0-9]+星", line):
            out.append(re.sub(r"\s{2,}", " ", rules21.apply(line).rstrip("。")))
            continue
        body = rules21.apply(line).rstrip("。")
        buf = (buf.rstrip("，。") + "，" + body) if buf else (prefix + body)
        if body.endswith("才能发动"):
            out.append(buf.rstrip("，") + "。")
            buf = ""
            continue
        if body.endswith(CONNECT):
            continue
        out.append(buf.rstrip("，") + "。")
        buf = ""
    if buf:
        out.append(buf.rstrip("，") + "。")
    return "\n".join(out)


if __name__ == "__main__":
    path = Path(sys.argv[1] if len(sys.argv) > 1 else "card6_input.txt")
    print(normalize(path.read_text(encoding="utf-8")))

