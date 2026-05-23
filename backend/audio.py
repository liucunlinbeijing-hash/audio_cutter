"""音频处理纯函数，依赖 pydub + ffmpeg。"""

from __future__ import annotations

import zipfile
from pathlib import Path
from typing import Iterable, Iterator

from pydub import AudioSegment


class AudioError(Exception):
    """音频处理相关业务异常。"""


def load_audio(path: Path) -> AudioSegment:
    """加载 AAC 音频，失败抛 AudioError。

    不强制指定 format，让 ffmpeg 自动探测容器：
    用户上传后缀为 .aac 的文件可能实际上是 m4a/mp4 容器（macOS 录音、各类
    工具导出都会这样），强制 format='aac' 会让 ffmpeg 按裸 ADTS 解析而失败。
    """
    try:
        return AudioSegment.from_file(str(path))
    except Exception as exc:  # pydub/ffmpeg 抛的异常类型多样，统一包装
        raise AudioError(f"音频加载失败: {exc}") from exc


# 新版 ffmpeg (8.x) 不再提供 'aac' muxer alias，必须显式用 ADTS 容器写裸 AAC 流
_AAC_EXPORT_FORMAT = "adts"


def duration_ms(audio: AudioSegment) -> int:
    return len(audio)


def split_iter(
    audio: AudioSegment,
    segments: Iterable[tuple[float, float]],
    output_dir: Path,
) -> Iterator[tuple[str, object]]:
    """按时间段拆分音频，生成器形式，逐段 yield 进度事件。

    yield 内容：
    - ("segment", index)：第 index 段即将开始 export
    - ("file", Path)：第 index 段 export 成功
    """
    output_dir.mkdir(parents=True, exist_ok=True)
    total_ms = len(audio)
    for index, (start_sec, end_sec) in enumerate(segments, start=1):
        yield ("segment", index)
        start_ms = max(0, int(start_sec * 1000))
        end_ms = min(total_ms, int(end_sec * 1000))
        segment = audio[start_ms:end_ms]
        out_path = output_dir / f"segment_{index}.aac"
        try:
            segment.export(str(out_path), format=_AAC_EXPORT_FORMAT)
        except Exception as exc:
            raise AudioError(f"第 {index} 段导出失败: {exc}") from exc
        yield ("file", out_path)


def split(
    audio: AudioSegment,
    segments: Iterable[tuple[float, float]],
    output_dir: Path,
) -> list[Path]:
    """按时间段拆分音频，返回输出文件路径列表。基于 split_iter 实现。"""
    files: list[Path] = []
    for kind, payload in split_iter(audio, segments, output_dir):
        if kind == "file":
            files.append(payload)  # type: ignore[arg-type]
    return files


def zip_files(files: list[Path], zip_path: Path) -> Path:
    """把若干文件打包成 zip。"""
    zip_path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
        for f in files:
            zf.write(f, arcname=f.name)
    return zip_path
