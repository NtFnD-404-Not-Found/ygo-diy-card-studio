"""后端配置：路径、模型参数、端口，全部可用环境变量覆盖。"""
from __future__ import annotations

import os
import sys
from pathlib import Path

APP_VERSION = os.getenv("YGO_VERSION", "1.0.2")

# 打包成 exe 后，程序目录是 exe 所在目录；源码运行时是项目根目录
# Android 版（Chaquopy）没有可写的程序目录：YGO_WEB/YGO_OUT 由入口显式指定
if getattr(sys, "frozen", False):
    ROOT = Path(sys.executable).resolve().parent
    WEB_DIR = Path(os.getenv("YGO_WEB", str(Path(getattr(sys, "_MEIPASS", ROOT)) / "web")))
else:
    ROOT = Path(__file__).resolve().parents[1]
    WEB_DIR = Path(os.getenv("YGO_WEB", str(ROOT / "web")))

CDB_CN = Path(os.getenv("YGO_CDB_CN", ROOT / "cards.cdb"))
CDB_JA = Path(os.getenv("YGO_CDB_JA", ROOT / "refs" / "ja-JP-cards.cdb"))
META_DB = Path(os.getenv("YGO_META_DB", ROOT / "ygo_cards_standard.db"))
MODEL_PATH = Path(os.getenv("YGO_MODEL_PATH", ROOT / "models" / "qwen2.5-1.5b-instruct-q4_k_m.gguf"))

HOST = os.getenv("YGO_HOST", "127.0.0.1")
PORT = int(os.getenv("YGO_PORT", "8077"))

N_CTX = int(os.getenv("YGO_N_CTX", "2048"))
N_THREADS = int(os.getenv("YGO_N_THREADS", str(max(2, (os.cpu_count() or 4) // 2))))
N_GPU_LAYERS = int(os.getenv("YGO_N_GPU_LAYERS", "0"))   # 0=纯 CPU；-1=全部层放 GPU
MAX_TOKENS = int(os.getenv("YGO_MAX_TOKENS", "512"))
LLM_ENABLED = os.getenv("YGO_LLM", "1") != "0"
LLM_TIMEOUT_S = float(os.getenv("YGO_LLM_TIMEOUT", "40"))

# 应用内「使用指南」：打包时 docs/ 会复制到 exe 同级的 docs/（spec 里也塞了一份进 _MEIPASS）
DOCS_DIR = Path(os.getenv("YGO_DOCS_DIR", ROOT / "docs"))


def _local_app_dir() -> Path | None:
    base = os.getenv("LOCALAPPDATA") or os.getenv("APPDATA")
    return Path(base) / "YGO-DIY-Card-Studio" if base else None


# 分发后的使用记录：打包版装到 Program Files 时程序目录不可写，
# 所以默认落到 %LOCALAPPDATA%\YGO-DIY-Card-Studio\logs；可用 YGO_LOG_DIR 覆盖，YGO_USAGE_LOG=0 关闭
def _default_log_dir() -> Path:
    env = os.getenv("YGO_LOG_DIR")
    if env:
        return Path(env)
    base = _local_app_dir()
    if base:
        return base / "logs"
    return ROOT / "logs"


USAGE_LOG_ENABLED = os.getenv("YGO_USAGE_LOG", "1") != "0"
LOG_DIR = _default_log_dir()


# DIY 卡自造字段表（标准库没有的字段编号），存到用户目录，升级不丢
def _default_data_dir() -> Path:
    env = os.getenv("YGO_DATA_DIR")
    if env:
        return Path(env)
    base = _local_app_dir()
    if base:
        return base / "data"
    return ROOT / "userdata"


LOCAL_DATA_DIR = _default_data_dir()

# 效果头 GGUF 适配器（当前 NW 训练版 eff_nw.gguf，35MB）：只用来预测"效果头"
# （SetType/SetCode/SetCategory），动作展开仍走规则引擎。YGO_LORA=0 可关闭；缺文件时自动当作没有。
LORA_MODEL_PATH = Path(os.getenv("YGO_LORA_MODEL", MODEL_PATH))
LORA_ADAPTER_PATH = Path(os.getenv("YGO_LORA_PATH", ROOT / "models" / "eff_nw.gguf"))
LORA_ENABLED = os.getenv("YGO_LORA", "1") != "0"
LORA_THREADS = int(os.getenv("YGO_N_THREADS", str(max(2, (os.cpu_count() or 4) // 2))))
# 只预测效果头，上下文不用大；768 够放下「卡名 + 整段效果 + 本效果」
LORA_N_CTX = int(os.getenv("YGO_LORA_N_CTX", "768"))





