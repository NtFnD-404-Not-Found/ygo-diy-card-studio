"""模型层：用 llama.cpp（llama-cpp-python）在本地跑 Qwen2.5-1.5B-Instruct，
把自然语言解析成槽位 JSON；失败时返回 None，由调用方回退到规则解析。
"""
from __future__ import annotations

import json
import logging
import re
import threading
import time
from pathlib import Path

from . import config
from ygoengine.corpus import ACTION_NAMES

log = logging.getLogger("ygo.llm")

SYSTEM_PROMPT = f"""把用户的游戏王效果描述转成 JSON。只输出 JSON，不要解释，没有的字段直接省略。

actions 只能取这些值：{",".join(ACTION_NAMES)}

目标格式：
{{"effects":[{{"timing":"触发时点","steps":[{{"actions":["破坏"],"targets":["对方场上"],"count":1}}]}}],
 "card":{{"name":"卡名","kind":"效果","attr":"光","race":"龙","level":4,"atk":1800,"def":1200}}}}

规则：
- timing 只写触发时点，如“这张卡特殊召唤成功时”“对方怪兽攻击时”，不含效果处理。
- 分号“；”分隔 = 多个效果；然后/接着/再/并 = 同一效果的多步。
- targets 从 [对方,自己,对方场上,自己场上,这张卡,卡组,墓地,手卡,额外卡组] 选；count 是数量，没写就省略。
- card 只在用户明确给出卡名/卡种/等级/攻击力等时才填，否则省略整个 card。
- 遇到口语先归一化再填：消失/扬了=破坏，康掉=无效，摸=抽，拉出来=特殊召唤。"""

FEWSHOT = [
    ("这张卡特殊召唤成功时，破坏对方场上的1张卡",
     '{"effects":[{"timing":"这张卡特殊召唤成功时","steps":[{"actions":["破坏"],"targets":["对方场上"],"count":1}]}]}'),
    ("四星光属性龙族，攻击力1800，出场时抽1张卡",
     '{"effects":[{"timing":"这张卡特殊召唤成功时","steps":[{"actions":["抽卡"],"targets":["自己"],"count":1}]}],"card":{"level":4,"attr":"光","race":"龙","atk":1800}}'),
]


def extract_json(text: str) -> dict | None:
    """模型可能带 markdown 代码块或前后废话，尽量把第一个完整 JSON 抠出来。"""
    if not text:
        return None
    text = text.strip()
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text, flags=re.S)
    try:
        return json.loads(text)
    except Exception:
        pass
    depth, start = 0, None
    for i, ch in enumerate(text):
        if ch == "{":
            if depth == 0:
                start = i
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0 and start is not None:
                try:
                    return json.loads(text[start: i + 1])
                except Exception:
                    start = None
    return None


class SlotLLM:
    def __init__(self, model_path: Path = None, enabled: bool = True):
        self.model_path = Path(model_path or config.MODEL_PATH)
        self.enabled = enabled
        self.llm = None
        self.lock = threading.Lock()
        self.load_error: str | None = None
        self.load_ms: float = 0.0
        self.calls = 0
        self.failures = 0
        self.last_latency_ms: float = 0.0

    # ---------------------------------------------------------------- 加载
    def load(self) -> bool:
        if not self.enabled:
            self.load_error = "disabled by config"
            return False
        if not self.model_path.exists():
            self.load_error = f"model not found: {self.model_path}"
            log.warning(self.load_error)
            return False
        try:
            from llama_cpp import Llama
        except Exception as e:  # 没装依赖
            self.load_error = f"llama_cpp import failed: {e}"
            log.warning(self.load_error)
            return False
        t0 = time.time()
        try:
            self.llm = Llama(
                model_path=str(self.model_path),
                n_ctx=config.N_CTX,
                n_threads=config.N_THREADS,
                n_gpu_layers=config.N_GPU_LAYERS,
                chat_format="chatml",
                verbose=False,
            )
        except Exception as e:
            self.load_error = f"load failed: {e}"
            log.exception("模型加载失败")
            return False
        self.load_ms = round((time.time() - t0) * 1000, 1)
        log.info("模型加载完成 %.0f ms", self.load_ms)
        return True

    @property
    def ready(self) -> bool:
        return self.llm is not None

    def status(self) -> dict:
        return {
            "ready": self.ready,
            "model": self.model_path.name,
            "model_exists": self.model_path.exists(),
            "chat_format": "chatml",
            "n_ctx": config.N_CTX,
            "n_threads": config.N_THREADS,
            "n_gpu_layers": config.N_GPU_LAYERS,
            "load_ms": self.load_ms,
            "calls": self.calls,
            "failures": self.failures,
            "last_latency_ms": self.last_latency_ms,
            "error": self.load_error,
        }

    # ---------------------------------------------------------------- 调用
    def parse(self, query: str) -> dict | None:
        if not self.ready:
            return None
        messages = [{"role": "system", "content": SYSTEM_PROMPT}]
        for q, a in FEWSHOT:
            messages.append({"role": "user", "content": q})
            messages.append({"role": "assistant", "content": a})
        messages.append({"role": "user", "content": query})

        t0 = time.time()
        try:
            with self.lock:
                out = self.llm.create_chat_completion(
                    messages=messages,
                    temperature=0.0,
                    top_p=1.0,
                    max_tokens=config.MAX_TOKENS,
                    response_format={"type": "json_object"},
                )
            text = out["choices"][0]["message"]["content"]
        except Exception as e:
            self.failures += 1
            self.last_latency_ms = round((time.time() - t0) * 1000, 1)
            log.warning("模型调用失败: %s", e)
            return None
        self.calls += 1
        self.last_latency_ms = round((time.time() - t0) * 1000, 1)
        data = extract_json(text)
        if data is None:
            self.failures += 1
            log.warning("模型输出无法解析成 JSON: %r", text[:120])
        return data

    def generate(self, system: str, user: str) -> str | None:
        """通用补全（luaforge 的谓词改写用），失败返回 None。"""
        if not self.ready:
            return None
        messages = [{"role": "system", "content": system},
                    {"role": "user", "content": user}]
        t0 = time.time()
        try:
            with self.lock:
                out = self.llm.create_chat_completion(
                    messages=messages, temperature=0.0, top_p=1.0,
                    max_tokens=96, response_format={"type": "json_object"})
            text = out["choices"][0]["message"]["content"]
        except Exception as e:
            self.failures += 1
            self.last_latency_ms = round((time.time() - t0) * 1000, 1)
            log.warning("模型补全失败: %s", e)
            return None
        self.calls += 1
        self.last_latency_ms = round((time.time() - t0) * 1000, 1)
        return text
