"""启动入口：python run_backend.py（打包后即 ygo-backend.exe）。"""
from __future__ import annotations

import sys

# 控制台默认是 GBK，中文日志会变乱码；统一切成 UTF-8（重定向到文件时也一致）
for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

import uvicorn

from backend import config
from backend.server import app

if __name__ == "__main__":
    uvicorn.run(app, host=config.HOST, port=config.PORT,
                loop="asyncio", http="h11", log_level="info")
    sys.exit(0)
