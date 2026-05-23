"""FastAPI 应用：API 路由 + 前端静态资源。"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Iterator, Literal

from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import audio, storage

PROJECT_ROOT = Path(__file__).resolve().parent.parent
FRONTEND_DIR = PROJECT_ROOT / "frontend"

app = FastAPI(title="音频剪辑工具")


# ----- Schemas -----

class UploadResponse(BaseModel):
    session_id: str
    duration_ms: int
    audio_url: str


class Segment(BaseModel):
    start: float = Field(ge=0)
    end: float = Field(gt=0)


class SplitRequest(BaseModel):
    session_id: str
    segments: list[Segment]
    package: Literal["single", "zip"] = "single"


# 注：/api/split 改为 NDJSON 流后，DownloadFile / SplitResponse 已删除，
# 文件信息直接以 dict 形式在流中传递。


# ----- API 路由 -----

@app.post("/api/upload", response_model=UploadResponse)
async def upload(file: UploadFile = File(...)) -> UploadResponse:
    session_id = storage.create_session()
    target = storage.input_path(session_id)
    # 分块写入，避免大文件占用内存
    with target.open("wb") as f:
        while chunk := await file.read(1024 * 1024):
            f.write(chunk)
    try:
        seg = audio.load_audio(target)
    except audio.AudioError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return UploadResponse(
        session_id=session_id,
        duration_ms=audio.duration_ms(seg),
        audio_url=f"/api/audio/{session_id}",
    )


def _detect_audio_mime(path: Path) -> str:
    """根据文件头猜测音频 MIME，避免浏览器按错误格式解码导致卡住。"""
    try:
        with open(path, "rb") as f:
            head = f.read(16)
    except OSError:
        return "application/octet-stream"
    # MP4/M4A 容器：bytes 4-8 == 'ftyp'
    if len(head) >= 8 and head[4:8] == b"ftyp":
        return "audio/mp4"
    # ADTS AAC：12-bit sync word 0xFFF
    if len(head) >= 2 and head[0] == 0xFF and (head[1] & 0xF0) == 0xF0:
        return "audio/aac"
    # MP3：ID3 标签或裸帧
    if head[:3] == b"ID3":
        return "audio/mpeg"
    # WAV
    if head[:4] == b"RIFF" and head[8:12] == b"WAVE":
        return "audio/wav"
    return "application/octet-stream"


@app.get("/api/audio/{session_id}")
def get_audio(session_id: str) -> FileResponse:
    if not storage.session_exists(session_id):
        raise HTTPException(status_code=404, detail="session 不存在")
    path = storage.input_path(session_id)
    if not path.exists():
        raise HTTPException(status_code=404, detail="音频文件不存在")
    return FileResponse(str(path), media_type=_detect_audio_mime(path))


def _ndjson(obj: dict) -> str:
    return json.dumps(obj, ensure_ascii=False) + "\n"


@app.post("/api/split")
def split_audio(req: SplitRequest) -> StreamingResponse:
    """流式拆分：边干活边推 NDJSON 进度事件。

    入参校验失败 → HTTPException（4xx，不进流）。
    校验通过 → 200 + application/x-ndjson 流，事件类型见 protocol。
    """
    if not storage.session_exists(req.session_id):
        raise HTTPException(status_code=404, detail="session 不存在")
    if not req.segments:
        raise HTTPException(status_code=400, detail="至少需要一个时间段")

    input_file = storage.input_path(req.session_id)
    if not input_file.exists():
        raise HTTPException(status_code=404, detail="音频文件不存在")

    # 提前做一次轻量校验：开始 < 结束。总时长上界要等加载后才能校，放到流里。
    for i, s in enumerate(req.segments, start=1):
        if s.start >= s.end:
            raise HTTPException(
                status_code=400, detail=f"第 {i} 段：开始时间必须小于结束时间"
            )

    def event_stream() -> Iterator[str]:
        total = len(req.segments)
        yield _ndjson({"type": "start", "total_segments": total, "mode": req.package})

        # 加载音频
        yield _ndjson({"type": "loading"})
        try:
            seg = audio.load_audio(input_file)
        except audio.AudioError as exc:
            yield _ndjson({"type": "error", "detail": str(exc)})
            return
        total_sec = audio.duration_ms(seg) / 1000.0
        yield _ndjson({"type": "loaded", "duration_ms": audio.duration_ms(seg)})

        # 时长上界校验
        pairs: list[tuple[float, float]] = []
        for i, s in enumerate(req.segments, start=1):
            if s.end > total_sec + 0.001:
                yield _ndjson(
                    {
                        "type": "error",
                        "detail": f"第 {i} 段：结束时间超过音频总时长",
                    }
                )
                return
            pairs.append((s.start, min(s.end, total_sec)))

        # 清空旧输出
        out_dir = storage.output_dir(req.session_id)
        for old in out_dir.glob("*"):
            try:
                old.unlink()
            except OSError:
                pass

        # 逐段导出
        files: list[Path] = []
        try:
            for kind, payload in audio.split_iter(seg, pairs, out_dir):
                if kind == "segment":
                    yield _ndjson(
                        {"type": "segment", "index": payload, "total": total}
                    )
                elif kind == "file":
                    files.append(payload)  # type: ignore[arg-type]
        except audio.AudioError as exc:
            yield _ndjson({"type": "error", "detail": str(exc)})
            return

        # zip 打包（如需要）
        if req.package == "zip":
            yield _ndjson({"type": "zipping"})
            try:
                zip_path = audio.zip_files(files, out_dir / "segments.zip")
            except Exception as exc:
                yield _ndjson({"type": "error", "detail": f"打包失败: {exc}"})
                return
            out_files = [
                {
                    "name": zip_path.name,
                    "url": f"/api/download/{req.session_id}/{zip_path.name}",
                }
            ]
        else:
            out_files = [
                {
                    "name": f.name,
                    "url": f"/api/download/{req.session_id}/{f.name}",
                }
                for f in files
            ]

        yield _ndjson({"type": "done", "files": out_files})

    return StreamingResponse(
        event_stream(),
        media_type="application/x-ndjson",
        # 关闭中间代理的缓冲（本地直连一般无影响，加上更稳）
        headers={"X-Accel-Buffering": "no", "Cache-Control": "no-cache"},
    )


@app.get("/api/download/{session_id}/{filename}")
def download(session_id: str, filename: str) -> FileResponse:
    if not storage.session_exists(session_id):
        raise HTTPException(status_code=404, detail="session 不存在")
    # 防止路径穿越
    if "/" in filename or ".." in filename:
        raise HTTPException(status_code=400, detail="非法文件名")
    path = storage.output_dir(session_id) / filename
    if not path.exists():
        raise HTTPException(status_code=404, detail="文件不存在")
    media = "application/zip" if filename.endswith(".zip") else "audio/aac"
    return FileResponse(str(path), media_type=media, filename=filename)


# ----- 前端静态资源 -----

@app.get("/")
def index() -> FileResponse:
    return FileResponse(str(FRONTEND_DIR / "index.html"))


# 兜底静态文件挂载在最后，避免覆盖 /api/* 路由
app.mount("/static", StaticFiles(directory=str(FRONTEND_DIR)), name="static")
