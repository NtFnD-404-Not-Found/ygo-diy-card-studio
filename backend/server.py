"""HTTP 后端：/health /api/info /api/parse /api/generate。

模型可用时走 LLM 解析槽位，失败自动回退规则解析；
两条路径最终都进入 ygoengine 的原文拼装。
"""
from __future__ import annotations

import json
import logging
import platform
import re
import sys
import threading
import time
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Literal

from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

import ygoengine
from ygoengine import ACTION_NAMES, KIND_CN, parse as rule_parse
from ygoengine.compose import DEFAULT_CARD
from ygoengine.rules import ATTR_CN2JA, RACE_CN2JA, normalize_slots

from . import config, diy_fields, feedback, normalize_service
from .llm import SlotLLM

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
log = logging.getLogger("ygo.api")

STATE: dict = {"corpus": None, "llm": None, "started_at": time.time()}

_usage_lock = threading.Lock()

_MD = None
_guide_cache: dict[str, tuple[float, str]] = {}


def _guide_path() -> Path | None:
    """找使用指南：源码/安装目录的 docs/，或打包进 _MEIPASS 的那份。"""
    cands = [config.DOCS_DIR / "user_guide.md",
             Path(getattr(sys, "_MEIPASS", config.ROOT)) / "docs" / "user_guide.md"]
    return next((p for p in cands if p.is_file()), None)


def _guide_html() -> str:
    """docs/user_guide.md → HTML（带表格），按 mtime 缓存，改文档不用重启。"""
    global _MD
    path = _guide_path()
    if path is None:
        raise HTTPException(404, "使用指南文件缺失（docs/user_guide.md）")
    mtime = path.stat().st_mtime
    cached = _guide_cache.get(str(path))
    if cached and cached[0] == mtime:
        return cached[1]
    if _MD is None:
        from markdown_it import MarkdownIt
        _MD = MarkdownIt("commonmark", {"html": False}).enable("table").enable("strikethrough")
    html = _MD.render(path.read_text(encoding="utf-8"))
    _guide_cache[str(path)] = (mtime, html)
    return html


def log_usage(rec: dict) -> None:
    """把每次生成记到 logs/usage.jsonl，供分发后回收「哪些卡要手改」。任何异常都不影响主流程。"""
    if not config.USAGE_LOG_ENABLED:
        return
    try:
        out = config.LOG_DIR / "usage.jsonl"
        out.parent.mkdir(parents=True, exist_ok=True)
        with _usage_lock, out.open("a", encoding="utf-8") as f:
            f.write(json.dumps({"ts": time.strftime("%Y-%m-%d %H:%M:%S"),
                                "version": config.APP_VERSION, **rec}, ensure_ascii=False) + "\n")
    except Exception as exc:  # noqa: BLE001 - 记录失败不能影响出图
        log.warning("使用记录写入失败：%s", exc)


@asynccontextmanager
async def lifespan(app: FastAPI):
    t0 = time.time()
    log.info("加载双语语料 ...")
    STATE["corpus"] = ygoengine.load_bilingual(config.CDB_CN, config.CDB_JA, config.META_DB)
    log.info("语料就绪 %s，耗时 %.1fs", STATE["corpus"].stats, time.time() - t0)
    llm = SlotLLM(config.MODEL_PATH, enabled=config.LLM_ENABLED)
    if llm.load():
        log.info("模型就绪：%s", llm.status())
    else:
        log.warning("模型不可用（%s），将只用规则解析", llm.load_error)
    STATE["llm"] = llm
    yield
    log.info("后端退出")


app = FastAPI(title="YGO DIY Card Backend", version=config.APP_VERSION, lifespan=lifespan)
app.add_middleware(
    CORSMiddleware, allow_origins=["*"], allow_credentials=False,
    allow_methods=["*"], allow_headers=["*"],
)


@app.middleware("http")
async def _never_die(request: Request, call_next):
    """生成器偶尔会用 SystemExit 表达「生成不了」；它继承 BaseException，
    Starlette 默认不会兜住，会直接把整个进程带走。这里兜一层，保证服务不挂。"""
    try:
        return await call_next(request)
    except BaseException as exc:  # noqa: BLE001 - 有意兜底
        log.exception("请求处理中断")
        return JSONResponse({"detail": f"内部中断：{type(exc).__name__}: {exc}"}, status_code=500)


class CardFields(BaseModel):
    name: str | None = None
    name_ja: str | None = None
    kind: str | None = Field(default=None, description="效果/通常/融合/同调/超量/连接/仪式/灵摆/魔法卡/陷阱卡")
    attr: str | None = None
    race: str | None = None
    level: str | int | None = None
    atk: str | int | None = None
    def_: str | int | None = Field(default=None, alias="def")
    model_config = {"populate_by_name": True}


class ParseRequest(BaseModel):
    query: str = Field(..., min_length=1, max_length=400)
    engine: Literal["auto", "llm", "rules"] = "auto"


class GenerateRequest(ParseRequest):
    card: CardFields | None = None


def _clean_card(fields: dict | None) -> dict:
    out = {}
    for k, v in (fields or {}).items():
        if v is None or v == "":
            continue
        if k == "def_":
            k = "def"
        if k == "kind" and v not in KIND_CN:
            continue
        if k == "attr" and v not in ATTR_CN2JA:
            continue
        if k == "race" and v not in RACE_CN2JA:
            continue
        if k in ("level", "atk", "def"):
            v = str(v)
        out[k] = v
    return out


def _actions_in_query(slots: list[dict], query: str) -> tuple[bool, str | None]:
    """模型偶尔会把示例答案照抄回来；用词表反查原文，动作在原文里一个都找不到就判为不可信。"""
    from ygoengine.corpus import ACTIONS
    pat = dict(ACTIONS)
    missing = []
    for eff in slots:
        for st in eff["steps"]:
            for a in st["actions"]:
                if a not in query and not re.search(pat[a], query):
                    missing.append(a)
    if missing:
        return False, f"模型给出的动作 {sorted(set(missing))} 在原文里找不到，判定为不可信"
    return True, None


def _targets_in_query(slots: list[dict], query: str) -> tuple[bool, str | None]:
    """位置类对象（墓地/卡组/手卡/额外/场上）如果原文没提，说明模型在编，判为不可信。"""
    from ygoengine.rules import TARGETS
    pat = dict(TARGETS)
    loc = {"墓地", "卡组", "手卡", "额外卡组", "对方场上", "自己场上"}
    bad = []
    for eff in slots:
        for st in eff["steps"]:
            for t in st["targets"]:
                if t in loc and not re.search(pat[t], query):
                    bad.append(t)
    if bad:
        return False, f"模型给出的位置 {sorted(set(bad))} 在原文里找不到"
    return True, None


def _merge_rule_raw(slots: list[dict], query: str) -> tuple[list[dict], str | None]:
    """模型只给槽位、不给原句；用规则解析把 raw 补回去，检索时才有字面相似度可用。"""
    rules = rule_parse(query)
    if len(rules) != len(slots):
        return slots, "模型效果数=%d 与规则=%d 不一致，raw 未补齐" % (len(slots), len(rules))
    filled = 0
    for s, r in zip(slots, rules):
        if len(s["steps"]) != len(r["steps"]):
            continue
        for st, rt in zip(s["steps"], r["steps"]):
            if not st.get("raw"):
                st["raw"] = rt.get("raw", "")
                filled += 1
    return slots, (f"已用规则补齐 {filled} 个步骤的原文" if filled else None)


def resolve_slots(query: str, engine: str) -> tuple[list[dict], str, dict, str | None]:
    """auto = 规则优先、模型兜底；llm = 强制用模型（仍要过校验）；rules = 只用规则。"""
    from ygoengine.rules import parse_card_fields

    llm: SlotLLM = STATE["llm"]
    card_fields = parse_card_fields(query)
    rules = rule_parse(query)

    def run_llm() -> tuple[list[dict], dict, str | None]:
        if not (llm and llm.ready):
            raise HTTPException(status_code=503,
                                detail=f"模型不可用：{llm.load_error if llm else 'not loaded'}")
        data = llm.parse(query)
        if not data:
            raise HTTPException(status_code=502, detail="模型调用失败或输出不是 JSON")
        slots = normalize_slots(data)
        if not slots:
            raise HTTPException(status_code=502, detail="模型输出里没有可用的动作")
        for check in (_actions_in_query, _targets_in_query):
            ok, why = check(slots, query)
            if not ok:
                raise HTTPException(status_code=502, detail=why)
        slots, merge_note = _merge_rule_raw(slots, query)
        card = data.get("card") if isinstance(data.get("card"), dict) else {}
        return slots, {**card_fields, **_clean_card(card)}, merge_note

    if engine == "rules":
        return rules, "rules", card_fields, None

    if engine == "llm":
        try:
            slots, card, note = run_llm()
            return slots, "llm", card, note
        except HTTPException as e:
            if not rules:
                raise
            return rules, "rules", card_fields, f"模型结果不可信（{e.detail}），已回退规则解析"

    # auto
    if rules:
        return rules, "rules", card_fields, None
    if not (llm and llm.ready):
        return [], "rules", card_fields, "规则没解析出动作，模型也不可用"
    try:
        slots, card, note = run_llm()
        return slots, "llm", card, note
    except HTTPException as e:
        return [], "rules", card_fields, f"规则没解析出动作，模型也没给出可信结果（{e.detail}）"


@app.get("/health")
def health():
    llm: SlotLLM = STATE["llm"]
    corpus = STATE["corpus"]
    lora = _lora_predictor()
    return {
        "status": "ok" if corpus else "loading",
        "version": config.APP_VERSION,
        "uptime_s": round(time.time() - STATE["started_at"], 1),
        "corpus": corpus.stats if corpus else None,
        "model": llm.status() if llm else None,
        "lora": {"available": bool(lora), "adapter": config.LORA_ADAPTER_PATH.name}
        if lora else {"available": False},
        "usage_log": str(config.LOG_DIR / "usage.jsonl") if config.USAGE_LOG_ENABLED else None,
    }


@app.get("/api/guide")
def api_guide():
    """应用内「使用指南」：docs/user_guide.md 渲染成 HTML，前端弹窗直接显示。"""
    path = _guide_path()
    return {"title": "使用指南", "version": config.APP_VERSION,
            "file": str(path) if path else "", "html": _guide_html()}


@app.get("/api/info")
def info():
    corpus = STATE["corpus"]
    if not corpus:
        raise HTTPException(status_code=503, detail="语料尚未加载")
    return {
        "version": config.APP_VERSION,
        "actions": ACTION_NAMES,
        "kinds": list(KIND_CN.keys()),
        "attrs": list(ATTR_CN2JA.keys()),
        "races": list(RACE_CN2JA.keys()),
        "default_card": DEFAULT_CARD,
        "corpus": corpus.stats,
        "engine": {
            "llm_ready": bool(STATE["llm"] and STATE["llm"].ready),
            "fallback": "rules",
        },
    }


@app.post("/api/parse")
def api_parse(req: ParseRequest):
    t0 = time.time()
    query = req.query.strip()
    slots, engine_used, card_from_llm, note = resolve_slots(query, req.engine)
    return {
        "query": query,
        "engine": engine_used,
        "note": note,
        "effects": slots,
        "card": card_from_llm or None,
        "elapsed_ms": round((time.time() - t0) * 1000, 1),
    }


@app.post("/api/generate")
def api_generate(req: GenerateRequest):
    t0 = time.time()
    query = req.query.strip()
    slots, engine_used, card_from_llm, note = resolve_slots(query, req.engine)
    if not slots:
        raise HTTPException(status_code=422, detail="没能解析出动作，换成更直白的说法（破坏/特殊召唤/加入手卡/抽卡/无效…）")

    card = {**DEFAULT_CARD, **card_from_llm, **_clean_card(req.card.model_dump(by_alias=True) if req.card else None)}
    corpus = STATE["corpus"]
    result = ygoengine.generate(query, corpus, card, slots)
    # 文本生成与标准化合并成一步：模型出的中文描述直接过 rules21 + textsim
    norm = None
    try:
        norm = normalize_service.normalize(result.get("text_cn") or "")
    except Exception:
        log.warning("生成后标准化失败，保留原描述", exc_info=True)
    if norm and norm["changed"]:
        result["text_cn_raw"] = result.get("text_cn")
        result["text_cn"] = norm["text"]
    return {
        "engine": engine_used,
        "note": note,
        "norm": norm,
        "elapsed_ms": round((time.time() - t0) * 1000, 1),
        "card": card,
        **result,
    }


class NormalizeRequest(BaseModel):
    text: str = Field(..., min_length=1, max_length=4000)
    limit: int = Field(default=200, ge=60, le=1000)
    translate: bool = True    # 是否附官方日文对照（按段检索，不改中文）


@app.post("/api/normalize")
def api_normalize(req: NormalizeRequest):
    """独立预览：把 DIY 效果文本规范成官方语体。

    生成流程里已自动标准化（/api/generate 生成后、/api/lua 生成前），
    这个接口留给「只想看标准化结果、不生成」的场合；① 页的按钮走这里，
    保留原文、只改术语/句式，日文用官方语料按段检索补对照。
    """
    try:
        body = normalize_service.normalize(req.text, limit=req.limit)
    except Exception:
        log.exception("标准化失败")
        raise HTTPException(status_code=422, detail="标准化失败，请把文本发回给作者")
    if req.translate:
        try:
            from ygoengine import ja_translate
            if STATE["corpus"]:
                ja = ja_translate.translate(body["text"], STATE["corpus"])
                body["text_ja"] = ja["text"]
                body["ja_matched"] = ja["matched"]
                body["ja_total"] = ja["total"]
            else:
                body["text_ja"] = ""
        except Exception:
            log.warning("日文对照失败", exc_info=True)
            body["text_ja"] = ""
    return body


class FeedbackRequest(BaseModel):
    """一条测试反馈：输入文本 + 生成结果 + 测试者修改 + 问题描述。"""
    text: str = Field(default="", max_length=4000)
    name: str = ""
    kind: str = ""
    id: int = 0
    mode: str = "lua"    # lua=② Lua 生成；normalize=① 文本标准化
    author: str = Field(default="", max_length=120)   # 署名（可选，用于标识反馈来源）
    generated_lua: str = Field(default="", max_length=100_000)
    edited_lua: str = Field(default="", max_length=100_000)
    # 反馈 v2：标准化任务单独传标准中/日文与规则上下文，导出时按中文正文做 diff（缺省自动兼容旧格式）
    generated_cn: str = Field(default="", max_length=20_000)
    generated_ja: str = Field(default="", max_length=20_000)
    norm_info: dict = Field(default_factory=dict)
    issue_type: str = "other"
    issue_note: str = Field(default="", max_length=4000)
    sandbox: list[str] = []
    warnings: list[str] = []
    header_lora: bool = False
    engine: str = ""
    elapsed_ms: float = 0


class LuaRequest(BaseModel):
    text: str = Field(..., min_length=1, max_length=600)
    name: str = "未命名DIY卡"
    kind: str = "效果"
    reuse: bool = False
    llm: bool = False
    header: bool = False   # 用 v4b LoRA 预测效果头（慢一点，但时点判断更准）
    normalize: bool = True   # 生成前自动把输入改写成官方语体（文本生成与标准化合并）
    id: int = Field(default=99900001, ge=1, le=268435455)
    # 3.6.13：人工覆盖每个效果的时点（{"1": {"type": "EFFECT_TYPE_QUICK_O"}}），覆盖后重新生成
    overrides: dict | None = None


_LUA_KIND = {"魔法卡": "spell", "陷阱卡": "trap", "融合": "fusion",
             "同调": "synchro", "超量": "xyz", "连接": "link"}


def _effect_text(eff) -> str:
    """把解析出来的效果拼回一段文本，喂给 LoRA（训练时就是这么拼的）。"""
    parts = [eff.timing or ""]
    parts += [getattr(st, "raw", "") or "" for st in eff.steps]
    return "".join(parts).strip()


def _lora_predictor():
    """按需创建（并缓存）header 预测器；加载失败只记日志，不影响规则生成。"""
    if not config.LORA_ENABLED:
        return None
    pred = STATE.get("lora")
    if pred is None:
        from backend.lua_lora import HeaderPredictor

        pred = HeaderPredictor(config.LORA_MODEL_PATH, config.LORA_ADAPTER_PATH,
                               n_threads=config.LORA_THREADS, n_ctx=config.LORA_N_CTX)
        STATE["lora"] = pred
    return pred if pred.available else None


def _lua_kind(kind: str) -> str:
    for k, v in _LUA_KIND.items():
        if kind.startswith(k):
            return v
    # 开发/接口调用会直接传 spell/trap/fusion…，按枚举值再认一次
    if kind in _LUA_KIND.values():
        return kind
    return "effect"


@app.post("/api/lua")
def api_lua(req: LuaRequest):
    """把效果文本编译成 ygopro Lua 脚本，并用沙盒跑一遍 initial_effect。"""
    import lua_sandbox
    import luaforge

    t0 = time.time()
    kind = _lua_kind(req.kind)
    text = req.text
    norm = None
    if req.normalize:
        try:
            norm = normalize_service.normalize(text)
            text = norm["text"]
        except Exception:
            log.warning("输入标准化失败，按原文生成", exc_info=True)
    header_gen = None
    lora_used = False
    try:
        effects = luaforge.parse_effects(text, kind if kind in ("fusion", "synchro", "xyz", "link") else None)
        gen = None
        if req.llm:
            srv = STATE.get("llm")
            if srv and srv.ready:
                gen = srv.generate
        if req.header:
            pred = _lora_predictor()
            if pred is not None:
                text_snapshot, name_snapshot, kind_label = text, req.name, req.kind

                def header_gen(eff, _pred=pred, _t=text_snapshot, _n=name_snapshot, _k=kind_label):
                    return _pred.predict(_n, _k, _t, _effect_text(eff))

                lora_used = True
        headers: list[dict] = []
        code = luaforge.render(effects, req.name, text, kind, reuse=req.reuse, gen=gen,
                               allow_stub=True, header_gen=header_gen,
                               overrides=req.overrides, debug=headers)
    except SystemExit as exc:
        raise HTTPException(status_code=422, detail=f"生成失败：{exc}")
    except Exception as exc:  # 输入异常不能变成 500 崩溃，返回可读原因
        log.exception("生成失败")
        raise HTTPException(status_code=422, detail=f"生成失败：{type(exc).__name__}: {exc}")
    code = f"-- 卡密：{req.id}（另存为 c{req.id}.lua）\n" + code
    try:
        problems = lua_sandbox.check(code)
    except Exception as exc:
        log.warning("沙盒校验异常：%s", exc)
        problems = [f"沙盒校验异常：{type(exc).__name__}: {exc}"]
    stub = "-- 未能从文本识别出可生成的动作" in code
    # 纯风味文本/召唤素材的卡：官方脚本本来就不注册效果，空脚本是正确结果
    empty = "-- 这张卡没有需要生成的效果" in code
    try:
        warnings = luaforge.check_refs(text, effects)
    except Exception as exc:
        log.warning("对照失败：%s", exc)
        warnings = []
    try:
        refs = [{k2: r[k2] for k2 in ("id", "name", "score")} for r in luaforge.retrieve(text, 2)]
    except Exception as exc:  # 检索库缺失不影响主流程
        log.warning("检索失败：%s", exc)
        refs = []
    elapsed_ms = round((time.time() - t0) * 1000, 1)
    log_usage({"kind": kind, "name": req.name, "text": text, "stub": stub,
               "empty": empty,
               "ok": not problems, "sandbox": problems, "warnings": warnings,
               "header_lora": lora_used, "norm_changed": bool(norm and norm["changed"]),
               "engine": "rules+lora_header" if lora_used else "rules",
               "code_len": len(code), "elapsed_ms": elapsed_ms})
    return {
        "code": code,
        "kind": kind,
        "name": req.name,
        "id": req.id,
        "filename": f"c{req.id}.lua",
        "sandbox": problems,
        "ok": not problems,
        "stub": stub,
        "empty": empty,
        "header_lora": lora_used,
        "headers": headers,
        "timing_options": [{"value": k, "label": v} for k, v in luaforge.TIMING_OPTIONS],
        "text": text,
        "text_norm": text if (norm and norm["changed"]) else None,
        "norm": norm,
        "refs": refs,
        "warnings": warnings,
        "elapsed_ms": elapsed_ms,
    }


@app.get("/api/usage/export")
def usage_export():
    """把本轮的所有使用记录（usage.jsonl）作为附件导出，方便测试者发回。"""
    path = config.LOG_DIR / "usage.jsonl"
    if not path.exists():
        raise HTTPException(status_code=404, detail="还没有使用记录")
    data = path.read_bytes()
    return Response(
        data,
        media_type="application/x-ndjson; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="usage.jsonl"'},
    )


@app.post("/api/feedback")
def api_feedback(req: FeedbackRequest):
    """收一条测试反馈：输入文本、生成结果、测试者修改、问题说明，导出时合成单个文件。"""
    srv = STATE.get("llm")
    env = {
        "程序版本": config.APP_VERSION,
        "Python": platform.python_version(),
        "系统": platform.platform(),
        "标题模型": "用了 LoRA" if req.header_lora else "未用",
        "语义模型就绪": bool(srv and srv.ready),
    }
    rec = feedback.append({
        "kind": req.kind,
        "mode": "normalize" if req.mode == "normalize" else "lua",
        "card_name": req.name,
        "card_id": req.id,
        "author": req.author.strip(),
        "text": req.text,
        "generated_lua": req.generated_lua,
        "edited_lua": req.edited_lua,
        "generated_cn": req.generated_cn,
        "generated_ja": req.generated_ja,
        "norm_info": req.norm_info or {},
        "issue_type": req.issue_type,
        "issue_note": req.issue_note,
        "sandbox": req.sandbox,
        "warnings": req.warnings,
        "header_lora": req.header_lora,
        "engine": req.engine,
        "elapsed_ms": req.elapsed_ms,
        "env": env,
    })
    log.info("收到反馈 %s（%s）", rec["id"], req.issue_type)
    return {"ok": True, "id": rec["id"], "count": len(feedback.load()),
            "path": str(config.LOG_DIR / "feedback.jsonl")}


@app.get("/api/feedback/export")
def feedback_export(fmt: str = "md", id: str | None = None):
    """导出反馈文件：默认导出「指定这一条」（id=...）；不带 id 时导出全部（归档用）。"""
    if id:
        rec = feedback.find(id)
        if rec is None:
            raise HTTPException(status_code=404, detail=f"找不到这条反馈：{id}")
        records = [rec]
    else:
        records = feedback.load()
    if not records:
        raise HTTPException(status_code=404, detail="还没有反馈记录")
    stamp = time.strftime("%Y%m%d_%H%M")
    short_id = re.sub(r"[^A-Za-z0-9_-]", "", id or "")[-8:]
    suffix = f"_{short_id}" if (id and short_id) else ""
    if fmt == "jsonl":
        data = feedback.render_jsonl(records)
        name, media = f"feedback_{stamp}{suffix}.jsonl", "application/x-ndjson; charset=utf-8"
    else:
        data = feedback.render_md(records, single=bool(id))
        name, media = f"feedback_{stamp}{suffix}.md", "text/markdown; charset=utf-8"
    return Response(data, media_type=media,
                    headers={"Content-Disposition": f'attachment; filename="{name}"'})


@app.post("/api/lua/file")
def api_lua_file(req: LuaRequest):
    """同 /api/lua，但直接以附件形式返回 .lua 文件（c<卡密>.lua）。"""
    data = api_lua(req)
    return Response(
        content=data["code"],
        media_type="text/plain; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{data["filename"]}"'},
    )


@app.post("/api/fields")
def api_fields(req: ParseRequest):
    """只做字段识别：卡名/种类/等级/属性/种族/攻守 + 逐效果的动作/对象/数量/筛选/代价/条件。"""
    import fieldmap
    import fields

    t0 = time.time()
    out = fields.extract(req.query)
    try:
        unknowns = fieldmap.scan_unknowns(req.query)
    except Exception as exc:
        log.warning("字段扫描失败：%s", exc)
        unknowns = []
    return {"text": req.query, "fields": out, "unknowns": unknowns,
            "elapsed_ms": round((time.time() - t0) * 1000, 1)}


class CodeRequest(BaseModel):
    kind: str
    token: str
    code: str


@app.get("/api/codes")
def api_codes():
    """用户确认过的 DIY 字段编码表。"""
    import fieldmap
    return {"kinds": fieldmap.KIND_LABEL, "table": fieldmap.load()}


@app.post("/api/codes")
def api_codes_add(req: CodeRequest):
    """记住一个字段编码；之后同一字段直接套用。"""
    import fieldmap
    ok, msg = fieldmap.save_code(req.kind, req.token, req.code)
    return {"ok": ok, "message": msg if not ok else "已记住，之后同一字段自动套用",
            "table": fieldmap.load()}


@app.delete("/api/codes/{kind}/{token}")
def api_codes_delete(kind: str, token: str):
    import fieldmap
    return {"ok": fieldmap.remove_code(kind, token), "table": fieldmap.load()}


class DiyFieldRequest(BaseModel):
    """新增一个 DIY 字段：名称 + 可选编号（不给就自动分配 0x1000+）。"""
    name: str = Field(default="", max_length=64)
    code: str = Field(default="", max_length=16)


def _diy_payload() -> dict:
    return {
        "ok": True,
        "fields": diy_fields.list_fields(),
        "next_code": diy_fields.next_code(),
        "official": len(fieldnames_table()),
        "path": str(diy_fields._path()),
    }


def fieldnames_table() -> dict:
    from . import fieldnames

    return fieldnames.table()


@app.get("/api/diy_fields")
def api_diy_fields():
    """DIY 字段库：名称 → IsSetCard 编号。"""
    return _diy_payload()


@app.post("/api/diy_fields")
def api_diy_fields_add(req: DiyFieldRequest):
    """新增 DIY 字段；与官方字段重名/重号、或与已有 DIY 冲突时返回 400。"""
    try:
        rec = diy_fields.add(req.name, req.code or None)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None
    out = _diy_payload()
    out["field"] = rec
    return out


@app.delete("/api/diy_fields/{name}")
def api_diy_fields_delete(name: str):
    if not diy_fields.remove(name):
        raise HTTPException(status_code=404, detail="没有这个 DIY 字段")
    return _diy_payload()


# 静态前端：放在所有 API 路由之后，避免抢路由
if config.WEB_DIR.exists():
    app.mount('/', StaticFiles(directory=str(config.WEB_DIR), html=True), name='web')
