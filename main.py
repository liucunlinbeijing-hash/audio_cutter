#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""音频剪辑工具入口：清理过期 session、启动 FastAPI、自动打开浏览器。"""

from __future__ import annotations

import threading
import time
import webbrowser

import uvicorn

from backend import storage

HOST = "127.0.0.1"
PORT = 8765


def open_browser_when_ready():
    # 简单地等服务起来再开浏览器
    time.sleep(1.0)
    webbrowser.open(f"http://{HOST}:{PORT}")


def main():
    storage.ensure_root()
    storage.cleanup_expired()
    threading.Thread(target=open_browser_when_ready, daemon=True).start()
    uvicorn.run("backend.app:app", host=HOST, port=PORT, log_level="info")


if __name__ == "__main__":
    main()
