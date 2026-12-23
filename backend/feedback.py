"""测试反馈：一次「输入 → 生成 → 人工修正 / 问题描述」收成一条记录，
导出成一个 Markdown 文件（可选 with jsonl），测试者直接把文件回传即可。

记录存在 logs/feedback.jsonl（一行一条），导出时才拼成单文件：
  - 每条含：时间、版本、任务（标准化 / Lua 生成）、卡名/种类/卡密、输入文本、生成结果、修改后内容、问题类型、说明、环境
  - 顶部汇总版本与条数，便于作者归档
"""
from __future__ import annotations

import difflib
import json
import random
import threading
import time

from . import config

_lock = threading.Lock()

ISSUE_CN = {
    "runtime_error": "运行报错",
    "wrong_effect": "效果不对",
    "missing": "空壳/漏效果",
    "ok": "样本（无问题）",
    "other": "其他",
    # 文本标准化页专用问题类型（旧值照常兼容）
    "over_edit": "误改（原文写对了）",
    "under_edit": "漏改（口语未规范化）",
    "term_style": "术语 / 句式不规范",
    "ja_mismatch": "日文对照不准",
}

MODE_CN = {
    "normalize": "文本标准化",
    "lua": "Lua 生成",
}


def _path():
    return config.LOG_DIR / "feedback.jsonl"


def append(rec: dict) -> dict:
    """追加一条反馈记录并返回带 id 的完整记录。"""
    rec = dict(rec)
    rec.setdefault("ts", time.strftime("%Y-%m-%d %H:%M:%S"))
    rec.setdefault("version", config.APP_VERSION)
    rec["id"] = f"fb-{time.strftime('%Y%m%d%H%M%S')}-{random.randint(100, 999)}"
    path = _path()
    path.parent.mkdir(parents=True, exist_ok=True)
    with _lock, path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    return rec


def load() -> list[dict]:
    path = _path()
    if not path.exists():
        return []
    out: list[dict] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            out.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    return out


def find(record_id: str) -> dict | None:
    """按 id 取单条记录（导出「这一条」用）。"""
    for r in load():
        if r.get("id") == record_id:
            return r
    return None


def _block(code: str, lang: str = "lua") -> str:
    code = (code or "").rstrip()
    # 防止 Lua 里出现 ``` 时截断 Markdown（极少见，仍兜底）
    return f"```{lang}\n{code}\n```"


def _diff(a: str, b: str) -> str:
    lines = list(difflib.unified_diff(
        (a or "").rstrip().splitlines(),
        (b or "").rstrip().splitlines(),
        fromfile="生成", tofile="修改后", lineterm="",
    ))
    if not lines:
        return ""
    return _block("\n".join(lines), "diff")


def _diff_stat(before: str, after: str) -> str:
    """这次修改改了多少：让导出文件表达「单次修改」，而不是整卡历史。"""
    old = (before or "").rstrip().splitlines()
    new = (after or "").rstrip().splitlines()
    added = removed = 0
    for line in difflib.ndiff(old, new):
        if line.startswith("+ "):
            added += 1
        elif line.startswith("- "):
            removed += 1
    if not added and not removed:
        return "无改动（与生成结果一致）"
    return f"改了 {added} 行、删了 {removed} 行"


def _split_pair(rec: dict) -> tuple[str, str]:
    """取标准化任务的「标准中文、日文对照」。

    新记录直接存 generated_cn / generated_ja；旧记录只存了拼在一起的
    「【中文】\\n…\\n\\n【日本語】\\n…」字符串，这里兼容拆回两段，避免 diff 混入日文段。
    """
    cn = (rec.get("generated_cn") or "").strip()
    ja = (rec.get("generated_ja") or "").strip()
    raw = rec.get("generated_lua") or ""
    if not cn and raw.startswith("【中文】"):
        parts = raw.split("【日本語】", 1)
        cn = parts[0].replace("【中文】", "", 1).strip()
        if len(parts) == 2:
            ja = ja or parts[1].strip()
    elif not cn:
        cn = raw.strip()
    if ja == "（未生成）":
        ja = ""
    return cn, ja


def _norm_info_lines(info: dict) -> list[str]:
    if not isinstance(info, dict) or not info:
        return []
    out: list[str] = []
    if info.get("chars") is not None:
        limit = info.get("limit")
        flag = "（超上限）" if info.get("over_limit") else ""
        out.append(f"- 字数：{info.get('chars')}" + (f" / 上限 {limit}" if limit else "") + flag)
    if info.get("hits"):
        out.append("- 命中改写规则：" + "、".join(str(x) for x in info["hits"]))
    if info.get("compressed"):
        out.append("- 同义压缩规则：" + "、".join(str(x) for x in info["compressed"]))
    if info.get("fields"):
        out.append("- 字段名归一：" + "、".join(str(x) for x in info["fields"]))
    if info.get("ja_total"):
        out.append(f"- 日文官方句检索：命中 {info.get('ja_matched')}/{info.get('ja_total')} 段")
    if info.get("checks"):
        out.append("- 规范自检提示：" + "；".join(str(x) for x in info["checks"]))
    return out


def _render_norm(rec: dict, issue: str, mode: str, title: str, idx: int, single: bool) -> list[str]:
    """标准化任务：分开「规则把原文改成了什么」与「测试者把生成结果改成了什么」两组 diff。"""
    gen_cn, gen_ja = _split_pair(rec)
    edited = (rec.get("edited_lua") or "").strip()
    raw_in = rec.get("text") or ""
    stat = _diff_stat(gen_cn, edited) if edited else "无（只反馈生成结果/问题）"
    suffix = " · 本次修改" if single else ""
    body = [
        "---",
        "",
        f"## {idx}. {rec.get('ts') or '-'} · {issue} · {mode} · {title}{suffix}",
        "",
        f"- 任务：{mode}　种类：{rec.get('kind') or '-'}",
        f"- 署名：{rec.get('author') or '（未留）'}",
        f"- 版本：{rec.get('version') or '-'}　引擎：{rec.get('engine') or '-'}"
        + (f"　耗时：{rec.get('elapsed_ms')} ms" if rec.get("elapsed_ms") else ""),
        f"- 人工修改量（生成中文 → 测试者修改后）：{stat}",
        "",
        "### 输入原文",
        "",
        _block(raw_in, "text"),
        "",
        "### 生成的标准中文",
        "",
        _block(gen_cn, "text"),
        "",
    ]
    d_rule = _diff(raw_in, gen_cn)
    body += ["### 原文 → 生成中文的差异（规则改动一览）", ""]
    body += ([d_rule, ""] if d_rule else ["（规则未改动原文）", ""])
    body += ["### 生成的日文对照", "", _block(gen_ja or "（未生成）", "text"), ""]
    info_lines = _norm_info_lines(rec.get("norm_info"))
    if info_lines:
        body += ["### 标准化上下文", ""] + info_lines + [""]
    if edited:
        body += ["### 测试者修改后的标准中文", "", _block(edited, "text"), ""]
        d_user = _diff(gen_cn, edited)
        if d_user:
            body += ["### 生成中文 → 测试者修改后差异", "", d_user, ""]
    if (rec.get("issue_note") or "").strip():
        body += ["### 问题说明", "", rec["issue_note"].strip(), ""]
    return body


def render_md(records: list[dict], single: bool = False) -> str:
    """把记录列表拼成一个可读的 Markdown 反馈文件（v2：标准化任务单独排版与 diff）。"""
    head = [
        "# YGO DIY 卡工坊 · 测试反馈",
        "",
        f"- 生成时间：{time.strftime('%Y-%m-%d %H:%M:%S')}",
        f"- 程序版本：{config.APP_VERSION}",
        f"- 记录条数：{len(records)}",
        "",
    ]
    if single and len(records) == 1:
        head += ["> 本文件只包含「这一次修改」的反馈（不是整卡历史）；把本文件发回即可。", ""]
    body: list[str] = []
    for i, r in enumerate(records, 1):
        issue = ISSUE_CN.get(r.get("issue_type") or "other", r.get("issue_type") or "其他")
        mode_key = r.get("mode") or "lua"
        mode = MODE_CN.get(mode_key, "Lua 生成")
        title = r.get("card_name") or ("（文本标准化）" if mode_key == "normalize" else "未命名 DIY 卡")
        if mode_key == "normalize":
            body += _render_norm(r, issue, mode, title, i, single)
            env = r.get("env") or {}
            if env:
                body += ["### 环境", ""] + [f"- {k}: {v}" for k, v in env.items()] + [""]
            continue
        edited = (r.get("edited_lua") or "").strip()
        stat = _diff_stat(r.get("generated_lua") or "", r.get("edited_lua") or "") if edited else "无（只反馈生成结果/问题）"
        suffix = " · 本次修改" if single else ""
        body += [
            "---",
            "",
            f"## {i}. {r.get('ts') or '-'} · {issue} · {mode} · {title}{suffix}",
            "",
            f"- 任务：{mode}　卡密：{r.get('card_id') or '-'}　种类：{r.get('kind') or '-'}",
            f"- 署名：{r.get('author') or '（未留）'}",
            f"- 版本：{r.get('version') or '-'}　引擎：{r.get('engine') or '-'}"
            + (f"　耗时：{r.get('elapsed_ms')} ms" if r.get("elapsed_ms") else ""),
            f"- 本次修改：{stat}",
            "",
            "### 输入文本",
            "",
            _block(r.get("text") or "", "text"),
            "",
            "### 生成结果",
            "",
            _block(r.get("generated_lua") or "", "lua"),
            "",
        ]
        if edited:
            body += ["### 测试者修改后", "", _block(edited, "lua"), ""]
            d = _diff(r.get("generated_lua") or "", edited)
            if d:
                body += ["### 修改差异", "", d, ""]
        if r.get("sandbox"):
            body += ["### 沙盒报错", ""] + [f"- {p}" for p in r["sandbox"]] + [""]
        if r.get("warnings"):
            body += ["### 生成警告", ""] + [f"- {w}" for w in r["warnings"]] + [""]
        if (r.get("issue_note") or "").strip():
            body += ["### 问题说明", "", r["issue_note"].strip(), ""]
        env = r.get("env") or {}
        if env:
            body += ["### 环境", ""] + [f"- {k}: {v}" for k, v in env.items()] + [""]
    return "\n".join(head + body) + "\n"


def render_jsonl(records: list[dict]) -> str:
    return "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in records)
