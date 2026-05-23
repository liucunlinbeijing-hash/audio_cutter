#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""音频剪辑工具端到端测试。

启动 FastAPI 服务，用 Playwright 驱动 Chromium 跑完整流程，
所有截图/日志写到 tests/artifacts/。
"""

from __future__ import annotations

import json
import os
import re
import shutil
import signal
import subprocess
import sys
import time
import urllib.request
from pathlib import Path
from typing import Any

from playwright.sync_api import (
    Page,
    TimeoutError as PWTimeoutError,
    sync_playwright,
)

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEMO_FILE = PROJECT_ROOT / "demo.aac"
ARTIFACTS = PROJECT_ROOT / "tests" / "artifacts"
BASE_URL = "http://127.0.0.1:8765"

HEADLESS = os.environ.get("HEADLESS", "0") == "1"
SLOW_MO_MS = 200

# 全局状态
results: list[tuple[int, str, str, str]] = []  # (num, name, status, msg)
console_log: list[str] = []
network_log: list[str] = []


# ---------- helpers ----------

def log(msg: str) -> None:
    print(f"[test] {msg}", flush=True)


def write_console_log() -> None:
    (ARTIFACTS / "console.log").write_text("\n".join(console_log), encoding="utf-8")


def write_network_log() -> None:
    (ARTIFACTS / "network.log").write_text("\n".join(network_log), encoding="utf-8")


def snap(page: Page, num: int, suffix: str = "") -> None:
    name = f"step{num}{('-' + suffix) if suffix else ''}.png"
    try:
        page.screenshot(path=str(ARTIFACTS / name), full_page=True)
    except Exception as e:
        log(f"screenshot failed: {e}")


def step(num: int, name: str, page: Page, fn) -> Any:
    """运行单个步骤，捕获异常并记录。"""
    log(f"=== Step {num}: {name}")
    try:
        ret = fn()
        results.append((num, name, "PASS", str(ret or "")))
        snap(page, num)
        return ret
    except Exception as e:
        results.append((num, name, "FAIL", str(e)))
        snap(page, num, "error")
        write_console_log()
        write_network_log()
        raise


# ---------- server lifecycle ----------

def kill_stale() -> None:
    subprocess.run(
        ["pkill", "-f", "uvicorn"],
        stderr=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
    )
    subprocess.run(
        ["pkill", "-f", "backend.app"],
        stderr=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
    )
    time.sleep(0.5)


def start_server() -> subprocess.Popen:
    py = PROJECT_ROOT / ".venv" / "bin" / "python"
    proc = subprocess.Popen(
        [str(py), "main.py"],
        cwd=str(PROJECT_ROOT),
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        start_new_session=True,
    )
    # 等服务起来（最多 15 秒）
    for _ in range(60):
        try:
            with urllib.request.urlopen(f"{BASE_URL}/", timeout=1) as r:
                if r.status == 200:
                    return proc
        except Exception:
            pass
        if proc.poll() is not None:
            out = proc.stdout.read().decode("utf-8", errors="replace") if proc.stdout else ""
            raise RuntimeError(f"server exited early:\n{out}")
        time.sleep(0.25)
    raise RuntimeError("server did not become reachable")


def stop_server(proc: subprocess.Popen) -> None:
    try:
        os.killpg(os.getpgid(proc.pid), signal.SIGTERM)
    except Exception:
        proc.terminate()
    try:
        proc.wait(timeout=5)
    except subprocess.TimeoutExpired:
        proc.kill()


# ---------- test scenarios ----------

def run(page: Page) -> None:
    # ---- Step 1: 页面加载 ----
    def s1():
        page.goto(BASE_URL, wait_until="domcontentloaded")
        title = page.title()
        assert "音频剪辑" in title, f"title 不包含 音频剪辑: {title!r}"
        btn = page.locator("#btn-split")
        assert btn.is_disabled(), "开始拆分按钮初始应该 disabled"
        return f"title={title!r}"

    step(1, "页面加载", page, s1)

    # ---- Step 2: 上传 demo.aac ----
    upload_info: dict = {}

    def s2():
        with page.expect_response(
            lambda r: r.url.endswith("/api/upload") and r.request.method == "POST",
            timeout=60_000,
        ) as info:
            page.locator("#file-input").set_input_files(str(DEMO_FILE))
        resp = info.value
        assert resp.status == 200, f"upload status={resp.status}, body={resp.text()}"
        body = resp.json()
        upload_info.update(body)
        assert body.get("duration_ms", 0) > 0, f"duration_ms={body.get('duration_ms')}"
        return f"duration_ms={body['duration_ms']}, session_id={body['session_id'][:8]}..."

    step(2, "上传 demo.aac", page, s2)

    # ---- Step 3: MIME 验证（关键回归） ----
    def s3():
        # 等 /api/audio/{id} 请求出现并完成（WaveSurfer 触发的）
        audio_url_path = upload_info["audio_url"]
        for entry in network_log:
            if audio_url_path in entry:
                # parse "GET http://... 200 audio/mp4"
                m = re.search(r"([\w/.+-]+/[\w/.+-]+)$", entry.split(" ")[-1])
                if m:
                    ct = m.group(1)
                    assert ct == "audio/mp4", f"Content-Type 应为 audio/mp4，实际 {ct}"
                    return f"Content-Type={ct}"
        # 如果尚未捕获，等一下再轮询
        deadline = time.time() + 10
        while time.time() < deadline:
            for entry in network_log:
                if audio_url_path in entry:
                    parts = entry.rsplit(" ", 1)
                    ct = parts[-1].strip()
                    assert ct == "audio/mp4", f"Content-Type 应为 audio/mp4，实际 {ct}"
                    return f"Content-Type={ct}"
            time.sleep(0.3)
        raise AssertionError(f"未捕获到 {audio_url_path} 的响应")

    step(3, "MIME 验证 (audio/mp4)", page, s3)

    # ---- Step 4: 解码完成 → 按钮解锁 ----
    def s4():
        try:
            page.wait_for_function(
                """() => {
                    const b = document.querySelector('#btn-play');
                    return b && !b.disabled;
                }""",
                timeout=30_000,
            )
        except PWTimeoutError:
            raise AssertionError("30 秒内 #btn-play 仍 disabled，浏览器解码可能失败")
        # 也确认 #btn-split 解锁
        assert not page.locator("#btn-split").is_disabled(), "#btn-split 仍 disabled"
        status_text = page.locator("#status").text_content() or ""
        assert "成功" in status_text or status_text == "", (
            f"状态栏未显示成功：{status_text!r}"
        )
        return f"status={status_text!r}"

    step(4, "解码完成（按钮解锁）", page, s4)

    # ---- Step 5: 添加 3 个拆分点 ----
    def s5():
        wf = page.locator("#waveform")
        box = wf.bounding_box()
        assert box, "#waveform 没有 bounding box"
        # 在 25%、50%、75% 位置点击
        for pct in (0.25, 0.50, 0.75):
            x = box["x"] + box["width"] * pct
            y = box["y"] + box["height"] / 2
            page.mouse.click(x, y)
            page.wait_for_timeout(300)
        # 段数应为 4
        rows = page.locator("#segment-list .segment-row")
        count = rows.count()
        assert count == 4, f"段数应为 4，实际 {count}"
        return f"rows={count}"

    step(5, "点击波形添加 3 个拆分点", page, s5)

    # ---- Step 6: 段时间合理 ----
    duration_sec = upload_info["duration_ms"] / 1000.0

    def s6():
        rows = page.locator("#segment-list .segment-row")
        n = rows.count()
        times = []
        for i in range(n):
            inputs = rows.nth(i).locator("input")
            start = inputs.nth(0).input_value()
            end = inputs.nth(1).input_value()
            times.append((start, end))
        # 首段 start
        assert times[0][0] == "00:00.00", f"第 1 段 start={times[0][0]!r}"
        # 末段 end 接近总时长
        last_end_str = times[-1][1]
        # 解析 mm:ss.xx
        m, s = last_end_str.split(":")
        last_end_sec = int(m) * 60 + float(s)
        assert abs(last_end_sec - duration_sec) < 0.1, (
            f"末段 end={last_end_sec}, 总时长={duration_sec}"
        )
        return f"times={times}"

    step(6, "段时间合理", page, s6)

    # ---- Step 7: 编辑时间输入 ----
    def s7():
        rows = page.locator("#segment-list .segment-row")
        # 改第 2 段 end 为总时长的 60%
        new_sec = duration_sec * 0.60
        # 格式化为 mm:ss.xx
        m = int(new_sec // 60)
        s = new_sec - m * 60
        new_text = f"{m:02d}:{s:05.2f}"
        end_input = rows.nth(1).locator("input").nth(1)
        end_input.fill(new_text)
        end_input.press("Tab")
        page.wait_for_timeout(500)
        # 校验第 3 段 start 同步更新
        third_start = rows.nth(2).locator("input").nth(0).input_value()
        assert third_start == new_text, (
            f"第 3 段 start 应同步为 {new_text}，实际 {third_start}"
        )
        return f"set={new_text}"

    step(7, "编辑时间输入同步", page, s7)

    # ---- Step 8: 删除一段 ----
    def s8():
        rows = page.locator("#segment-list .segment-row")
        before = rows.count()
        # 删第 2 行
        rows.nth(1).locator(".del-btn").click()
        page.wait_for_timeout(300)
        after = rows.count()
        assert after == before - 1, f"删除后段数 {after}，应该为 {before - 1}"
        # 序号重排
        first_label = (
            rows.nth(0).locator(".segment-index").text_content() or ""
        ).strip()
        assert first_label == "第 1 段", f"第 1 行序号 {first_label!r}"
        return f"rows={after}"

    step(8, "删除一段", page, s8)

    # ---- Step 9: 播放 ----
    def s9():
        prev_time_text = page.locator("#play-time").text_content() or ""
        page.locator("#btn-play").click()
        page.wait_for_timeout(2000)
        new_time_text = page.locator("#play-time").text_content() or ""
        btn_text = (page.locator("#btn-play").text_content() or "").strip()
        assert btn_text == "暂停", f"播放按钮文字应为 暂停，实际 {btn_text!r}"
        assert new_time_text != prev_time_text, (
            f"播放后时间未变化 prev={prev_time_text!r} new={new_time_text!r}"
        )
        return f"time {prev_time_text} -> {new_time_text}"

    step(9, "播放", page, s9)

    # ---- Step 10: 暂停 ----
    def s10():
        page.locator("#btn-play").click()
        page.wait_for_timeout(300)
        btn_text = (page.locator("#btn-play").text_content() or "").strip()
        assert btn_text == "播放", f"暂停后按钮文字应为 播放，实际 {btn_text!r}"
        return f"btn_text={btn_text}"

    step(10, "暂停", page, s10)

    # ---- Step 11: 单文件拆分（流式） ----
    expected_seg_count = page.locator("#segment-list .segment-row").count()

    def s11():
        with page.expect_response(
            lambda r: r.url.endswith("/api/split"), timeout=60_000
        ) as info:
            page.locator("#btn-split").click()
        resp = info.value
        assert resp.status == 200, f"split status={resp.status}"
        # Content-Type 在 Playwright 的 response 事件里被 Chromium 重分类成 json，
        # 实际 wire 上是 x-ndjson（curl 验证过）；用进度条到 100 作为端到端证据
        page.wait_for_function(
            """() => {
                const b = document.querySelector('#progress-bar');
                return b && Number(b.value) === 100;
            }""",
            timeout=120_000,
        )
        page.wait_for_selector("#download-section:not([hidden])", timeout=5000)
        rows = page.locator("#download-list .download-row").count()
        assert rows == expected_seg_count, (
            f"下载列表 {rows} 行 != 段数 {expected_seg_count}"
        )
        return f"files={rows}"

    step(11, "单文件拆分（流式）", page, s11)

    # ---- Step 12: 单文件下载（仅下载第 1 个）----
    def s12():
        first_btn = page.locator("#download-list .download-btn").first
        with page.expect_download(timeout=15_000) as dl_info:
            first_btn.click()
        dl = dl_info.value
        target = ARTIFACTS / f"single_{dl.suggested_filename}"
        dl.save_as(str(target))
        size = target.stat().st_size
        assert size > 0, f"下载文件大小为 0: {target}"
        return f"name={dl.suggested_filename}, size={size}"

    step(12, "单文件下载", page, s12)

    # ---- Step 13: 拖动 marker (best-effort) ----
    def s13():
        # WaveSurfer v7 region marker 是 #waveform 内的 part="region"
        # 选第一个红色 marker
        markers = page.locator("#waveform [part='region']")
        if markers.count() == 0:
            return "skip: 没有 marker"
        target = markers.first
        box = target.bounding_box()
        if not box:
            return "skip: marker 没有 bounding box"
        # 先记录该 marker 对应的段时间（取第 1 段 end，因为 marker 1 = 段 1/2 边界）
        rows = page.locator("#segment-list .segment-row")
        if rows.count() < 2:
            return "skip: 段不足"
        before = rows.nth(0).locator("input").nth(1).input_value()
        # 拖动 80 px
        start_x = box["x"] + box["width"] / 2
        start_y = box["y"] + box["height"] / 2
        page.mouse.move(start_x, start_y)
        page.mouse.down()
        page.mouse.move(start_x + 80, start_y, steps=10)
        page.mouse.up()
        page.wait_for_timeout(500)
        after = rows.nth(0).locator("input").nth(1).input_value()
        assert before != after, f"拖动后段时间未变化 before={before} after={after}"
        return f"{before} -> {after}"

    step(13, "拖动 marker (best-effort)", page, s13)

    # ---- Step 14: 点击预览按钮展开 mini 波形 ----
    def s14():
        rows = page.locator("#download-list .download-row")
        assert rows.count() >= 1, "下载列表为空"
        first_row = rows.first
        first_row.locator(".preview-btn").click()
        # 容器从 hidden 变可见
        page.wait_for_selector(
            "#download-list .download-row:first-child .mini-waveform:not([hidden])",
            timeout=5_000,
        )
        # WaveSurfer ready/decode 任一触发 → mini-play-btn 解锁;
        # 这是 "实例创建 + AAC 解码完成" 的端到端证据,比探 canvas DOM 更可靠
        page.wait_for_function(
            """() => {
                const b = document.querySelector(
                    '#download-list .download-row:first-child .mini-play-btn'
                );
                return b && !b.hidden && !b.disabled;
            }""",
            timeout=30_000,
        )
        btn_text = (first_row.locator(".mini-play-btn").text_content() or "").strip()
        return f"mini-play-btn={btn_text!r}"

    step(14, "预览展开 + mini 波形渲染", page, s14)

    # ---- Step 15: mini 播放/暂停 ----
    def s15():
        first_row = page.locator("#download-list .download-row").first
        play_btn = first_row.locator(".mini-play-btn")
        play_btn.click()
        page.wait_for_timeout(1_200)
        t1 = (play_btn.text_content() or "").strip()
        assert t1 == "暂停", f"点击后按钮应为 暂停,实际 {t1!r}"
        play_btn.click()
        page.wait_for_timeout(500)
        t2 = (play_btn.text_content() or "").strip()
        assert t2 == "播放", f"再次点击后按钮应为 播放,实际 {t2!r}"
        return f"{t1} -> {t2}"

    step(15, "mini 播放/暂停", page, s15)

    # ---- Step 16: 互斥(best-effort) ----
    def s16():
        rows = page.locator("#download-list .download-row")
        if rows.count() < 2:
            return "skip: 段不足 2"
        # 第 1 行先开播
        row1 = rows.nth(0)
        row1_play = row1.locator(".mini-play-btn")
        if (row1_play.text_content() or "").strip() != "暂停":
            row1_play.click()
            page.wait_for_timeout(600)
        assert (row1_play.text_content() or "").strip() == "暂停", (
            "第 1 行未进入播放状态"
        )
        # 展开第 2 行并播放
        row2 = rows.nth(1)
        row2.locator(".preview-btn").click()
        page.wait_for_function(
            """() => {
                const b = document.querySelectorAll(
                    '#download-list .download-row'
                )[1]?.querySelector('.mini-play-btn');
                return b && !b.hidden && !b.disabled;
            }""",
            timeout=30_000,
        )
        row2.locator(".mini-play-btn").click()
        page.wait_for_timeout(800)
        # 第 1 行应自动暂停
        t1 = (row1_play.text_content() or "").strip()
        assert t1 == "播放", f"第 2 行播放后第 1 行应自动暂停,实际 {t1!r}"
        return "row1 自动暂停"

    step(16, "播放互斥 (best-effort)", page, s16)


# ---------- main ----------

def main() -> int:
    # 清理 artifacts
    if ARTIFACTS.exists():
        shutil.rmtree(ARTIFACTS)
    ARTIFACTS.mkdir(parents=True)

    if not DEMO_FILE.exists():
        log(f"缺少 {DEMO_FILE}")
        return 2

    kill_stale()
    log("启动 server...")
    server = start_server()
    log("server ok")

    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(
                headless=HEADLESS,
                slow_mo=SLOW_MO_MS,
            )
            context = browser.new_context(accept_downloads=True)
            page = context.new_page()

            page.on(
                "console",
                lambda m: console_log.append(f"[{m.type}] {m.text}"),
            )
            page.on(
                "pageerror",
                lambda e: console_log.append(f"[pageerror] {e}"),
            )
            page.on(
                "response",
                lambda r: network_log.append(
                    f"{r.request.method} {r.url} {r.status} {r.headers.get('content-type', '')}"
                ),
            )

            try:
                run(page)
            except Exception as e:
                log(f"测试中断: {e}")
            finally:
                write_console_log()
                write_network_log()
                browser.close()
    finally:
        log("停止 server...")
        stop_server(server)

    # 报告
    print()
    print("=" * 70)
    for num, name, status, msg in results:
        tag = "[PASS]" if status == "PASS" else "[FAIL]"
        line = f"{tag} {num:2d}. {name}"
        if msg:
            line += f"  --  {msg}"
        print(line)
    failed = [r for r in results if r[2] != "PASS"]
    print()
    print(f"产物目录: {ARTIFACTS}")
    print(f"结果: {len(results) - len(failed)}/{len(results)} 通过")
    return 0 if not failed else 1


if __name__ == "__main__":
    sys.exit(main())
