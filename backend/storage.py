"""session 临时目录管理。"""

from __future__ import annotations

import shutil
import time
import uuid
from pathlib import Path

# 临时文件根目录，放在项目根目录下
TMP_ROOT = Path(__file__).resolve().parent.parent / ".tmp"

# session 过期时间（秒）
SESSION_TTL_SECONDS = 60 * 60


def ensure_root() -> None:
    """确保临时根目录存在。"""
    TMP_ROOT.mkdir(parents=True, exist_ok=True)


def cleanup_expired() -> None:
    """删除超过 TTL 的 session 子目录。"""
    if not TMP_ROOT.exists():
        return
    now = time.time()
    for child in TMP_ROOT.iterdir():
        if not child.is_dir():
            continue
        try:
            mtime = child.stat().st_mtime
        except FileNotFoundError:
            continue
        if now - mtime > SESSION_TTL_SECONDS:
            shutil.rmtree(child, ignore_errors=True)


def create_session() -> str:
    """创建一个新 session 并返回其 id。"""
    ensure_root()
    session_id = uuid.uuid4().hex
    session_dir(session_id).mkdir(parents=True, exist_ok=True)
    output_dir(session_id).mkdir(parents=True, exist_ok=True)
    return session_id


def session_dir(session_id: str) -> Path:
    return TMP_ROOT / session_id


def input_path(session_id: str) -> Path:
    return session_dir(session_id) / "input.aac"


def output_dir(session_id: str) -> Path:
    return session_dir(session_id) / "output"


def session_exists(session_id: str) -> bool:
    return session_dir(session_id).is_dir()
