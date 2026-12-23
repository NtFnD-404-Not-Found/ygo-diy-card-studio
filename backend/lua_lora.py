"""用 GGUF 版的 v4b LoRA 预测单个效果的"效果头"（SetType/SetCode/SetCategory/SetRange）。

为什么只预测效果头：v4b 学的是"一段效果文本 → 一个效果块的头部"，它在 74 个效果上
SetType/SetCode 同时命中 71.6%（HF bf16）。而规则引擎的强项是动作展开（SetTarget /
SetOperation 里的真实逻辑），弱项恰恰是"这条效果属于哪种时点"。所以让 LoRA 只负责头部、
规则负责身体，两边互补，生成的是能直接跑的完整脚本，而不是只有头的半成品。

模型文件：models/eff_nw.gguf（35MB，NW 训练），套在 models/qwen2.5-1.5b-instruct-q4_k_m.gguf 上。
- 桌面版：llama-cpp-python（llama_cpp.Llama）
- Android 版：Chaquopy + JNI（com.ygo.diy.LlamaJni，arm64-v8a）
"""
from __future__ import annotations

import logging
import re
import threading
from pathlib import Path

log = logging.getLogger("lua_lora")

# 与训练（lora_data/effect_v3.jsonl）完全一致的 system 提示，改一个字都会掉点
SYS = (
    "你是游戏王卡片的 Lua 脚本作者。只写这一个效果对应的 Lua 效果块："
    "local e=Effect.CreateEffect(c) 开头，SetType/SetCode/SetRange/SetTarget/SetOperation，"
    "最后 c:RegisterEffect(e)。不要写 initial_effect、不要写别的效果、不要写解释。"
)

_TYPE = re.compile(r"^EFFECT_TYPE_[A-Z_]+(?:\+EFFECT_TYPE_[A-Z_]+)*$")
_CODE = re.compile(r"^EVENT_[A-Z_0-9]+$")
_CAT = re.compile(r"^CATEGORY_[A-Z_]+(?:\+CATEGORY_[A-Z_]+)*$")
_RANGE = re.compile(r"^LOCATION_[A-Z_]+(?:\+LOCATION_[A-Z_]+)*$")


def _grab(text: str, name: str) -> str | None:
    """从生成的 Lua 里取 SetXxx(...) 的参数，做白名单校验，不合格一律丢掉。"""
    m = re.search(rf"Set{name}\(([^)]*)\)", text)
    if not m:
        return None
    val = m.group(1).strip()
    pat = {"Type": _TYPE, "Code": _CODE, "Category": _CAT, "Range": _RANGE}[name]
    return val if pat.match(val) else None


class HeaderPredictor:
    """懒加载的单例；llama.cpp 的 context 不是线程安全的，所以整段加锁。"""

    def __init__(self, model: Path, lora: Path, n_threads: int = 16, n_ctx: int = 1024):
        self.model = Path(model)
        self.lora = Path(lora)
        self.n_threads = n_threads
        self.n_ctx = n_ctx
        self._llm = None
        self._handle = 0
        self._cls = None
        self._lock = threading.Lock()
        self.error: str | None = None

    @property
    def available(self) -> bool:
        return self.model.exists() and self.lora.exists()

    def load(self) -> bool:
        if self._llm is not None or self._handle:
            return True
        if not self.available:
            self.error = f"缺少模型文件：{self.model.name} / {self.lora.name}"
            log.warning(self.error)
            return False
        try:
            from llama_cpp import Llama  # 桌面版
        except Exception:
            return self._load_android()
        try:
            self._llm = Llama(model_path=str(self.model), n_ctx=self.n_ctx,
                              n_threads=self.n_threads, lora_path=str(self.lora), verbose=False)
            log.info("LoRA 适配器已加载：%s", self.lora.name)
            return True
        except Exception as exc:  # 旧版 llama.cpp 可能不认识新 gguf 格式
            self.error = f"{type(exc).__name__}: {exc}"
            log.warning("LoRA 加载失败：%s", self.error)
            return False

    def _load_android(self) -> bool:
        try:
            from java import jclass  # Chaquopy
            self._cls = jclass("com.ygo.diy.LlamaJni")
            self._handle = self._cls.nativeLoad(str(self.model), str(self.lora),
                                                int(self.n_threads))
        except Exception as exc:
            self.error = f"{type(exc).__name__}: {exc}"
            log.warning("Android LoRA 加载失败：%s", self.error)
            return False
        if not self._handle:
            self.error = "nativeLoad 返回 0（模型/适配器加载失败）"
            log.warning(self.error)
            return False
        log.info("Android JNI LoRA 已加载：%s", self.lora.name)
        return True

    def predict(self, name: str, kind: str, full_text: str, effect_text: str,
                max_tokens: int = 96) -> dict | None:
        if not self.load():
            return None
        user = (f"卡名：{name}\n种类：{kind}\n整体效果文本：\n{full_text}\n\n"
                f"本效果：\n{effect_text}\n\n只输出这一段 Lua：")
        try:
            with self._lock:
                if self._handle:
                    prompt = (f"<|im_start|>system\n{SYS}<|im_end|>\n"
                              f"<|im_start|>user\n{user}<|im_end|>\n<|im_start|>assistant\n")
                    text = str(self._cls.nativeGenerate(self._handle, prompt, max_tokens, 0.0) or "")
                else:
                    out = self._llm.create_chat_completion(
                        messages=[{"role": "system", "content": SYS},
                                  {"role": "user", "content": user}],
                        max_tokens=max_tokens, temperature=0.0, top_p=1.0,
                    )
                    text = out["choices"][0]["message"]["content"] or ""
        except Exception as exc:
            log.warning("LoRA 推理失败：%s", exc)
            return None
        head = {"type": _grab(text, "Type"), "code": _grab(text, "Code"),
                "cat": _grab(text, "Category"), "range": _grab(text, "Range")}
        if not any(head.values()):
            return None
        return head

    def status(self) -> dict:
        return {"available": self.available, "loaded": self._llm is not None or bool(self._handle),
                "model": str(self.model), "lora": str(self.lora), "error": self.error}
