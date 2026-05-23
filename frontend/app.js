// 音频剪辑工具 - 前端业务逻辑
// 交互模型：点击波形添加拆分点；N 个拆分点把音频划分为 N+1 段

// ---- 时间格式工具 ----

function parseTime(text) {
    const s = String(text || "").trim();
    if (!s) return NaN;
    if (s.includes(":")) {
        const parts = s.split(":");
        if (parts.length !== 2) return NaN;
        const m = parseInt(parts[0], 10);
        const sec = parseFloat(parts[1]);
        if (Number.isNaN(m) || Number.isNaN(sec)) return NaN;
        return m * 60 + sec;
    }
    const v = parseFloat(s);
    return Number.isNaN(v) ? NaN : v;
}

function formatTime(seconds) {
    if (!Number.isFinite(seconds) || seconds < 0) seconds = 0;
    const h = Math.floor(seconds / 3600);
    const m = Math.floor((seconds % 3600) / 60);
    const s = seconds - h * 3600 - m * 60;
    const pad2 = (n) => String(n).padStart(2, "0");
    const padS = (n) => n.toFixed(2).padStart(5, "0");
    if (h > 0) return `${pad2(h)}:${pad2(m)}:${padS(s)}`;
    return `${pad2(m)}:${padS(s)}`;
}

// ---- 全局状态 ----

// 拆分点之间不能太接近，避免误触
const MIN_GAP_SEC = 0.2;

const state = {
    durationSec: 0,
    wavesurfer: null,
    regionsPlugin: null,
    // 拆分点的 region 列表，每项 { id, time, region }；按 time 升序保持
    splits: [],
    silent: false,
    // 下载列表中的 mini-WaveSurfer 实例列表，用于互斥暂停 + 批量销毁
    miniPlayers: [],
    // 用户选择的原始音频 File 对象 + 主波形使用的 blob URL
    audioFile: null,
    audioBlobUrl: null,
    // FFmpeg.wasm 实例懒加载;ffmpegLoading 保存加载中的 Promise 防并发
    ffmpeg: null,
    ffmpegLoading: null,
};

// ---- 元素引用 ----

const $ = (sel) => document.querySelector(sel);
const fileInput = $("#file-input");
const fileName = $("#file-name");
const fileDuration = $("#file-duration");
const btnPlay = $("#btn-play");
const playTime = $("#play-time");
const segmentList = $("#segment-list");
const btnSplit = $("#btn-split");
const statusEl = $("#status");
const downloadSection = $("#download-section");
const downloadList = $("#download-list");
const progressSection = $("#progress-section");
const progressBar = $("#progress-bar");
const progressPercent = $("#progress-percent");
const progressText = $("#progress-text");

function setStatus(msg, kind = "") {
    statusEl.textContent = msg || "";
    statusEl.className = "status" + (kind ? " " + kind : "");
}

// ---- 上传 ----

fileInput.addEventListener("change", () => {
    const file = fileInput.files && fileInput.files[0];
    if (!file) return;

    fileName.textContent = file.name;
    fileDuration.textContent = "";
    setStatus("正在加载音频...");
    btnPlay.disabled = true;
    btnSplit.disabled = true;
    downloadSection.hidden = true;

    // 释放上一份主音频的 blob URL,避免大文件内存泄漏
    if (state.audioBlobUrl) {
        URL.revokeObjectURL(state.audioBlobUrl);
    }
    state.audioFile = file;
    state.audioBlobUrl = URL.createObjectURL(file);
    state.durationSec = 0; // 等 WaveSurfer ready 后用 getDuration() 设置

    resetSplits();
    initWaveSurfer(state.audioBlobUrl);
});

// ---- WaveSurfer 初始化 ----

function initWaveSurfer(audioUrl) {
    // 换主音频时,旧段对应的 mini 预览全部失效,先清掉
    destroyAllMiniPlayers();
    if (state.wavesurfer) {
        state.wavesurfer.destroy();
        state.wavesurfer = null;
        state.regionsPlugin = null;
    }
    const regions = WaveSurfer.Regions.create();
    state.regionsPlugin = regions;
    state.wavesurfer = WaveSurfer.create({
        container: "#waveform",
        waveColor: "#9bbce0",
        progressColor: "#4a90d9",
        cursorColor: "#222",
        height: 120,
        plugins: [regions],
    });

    // 用 decode 和 ready 双重保险：浏览器对某些 AAC/m4a 变体只触发其中之一
    let unlocked = false;
    const unlock = () => {
        if (unlocked) return;
        unlocked = true;
        // 时长来自浏览器解码结果(无后端响应可参考)
        state.durationSec = state.wavesurfer.getDuration();
        fileDuration.textContent = "时长: " + formatTime(state.durationSec);
        btnPlay.disabled = false;
        btnSplit.disabled = false;
        updatePlayTime();
        renderSegments();
        setStatus("音频加载成功，点击波形即可添加拆分点", "ok");
    };
    state.wavesurfer.on("decode", unlock);
    state.wavesurfer.on("ready", unlock);
    state.wavesurfer.on("error", (err) => {
        console.error("WaveSurfer error:", err);
        setStatus("波形加载失败: " + (err && err.message ? err.message : err), "err");
        // 即使波形渲染失败，后端仍能拆分，所以允许用户继续操作
        btnSplit.disabled = false;
    });
    state.wavesurfer.on("timeupdate", updatePlayTime);
    state.wavesurfer.on("play", () => {
        btnPlay.textContent = "暂停";
        // 主波形开播时暂停所有 mini,保证同一时刻只一段在响
        state.miniPlayers.forEach((m) => {
            if (m.isPlaying()) m.pause();
        });
    });
    state.wavesurfer.on("pause", () => (btnPlay.textContent = "播放"));
    state.wavesurfer.on("finish", () => (btnPlay.textContent = "播放"));

    // 点击波形 = 添加拆分点
    state.wavesurfer.on("click", (relativeX) => {
        if (state.silent) return;
        const t = relativeX * state.durationSec;
        addSplitPoint(t);
    });

    // 拖拽 region（拆分点标记）→ 更新对应时间
    regions.on("region-updated", (region) => {
        if (state.silent) return;
        onMarkerDragged(region);
    });

    // 触发加载
    state.wavesurfer.load(audioUrl);
}

function updatePlayTime() {
    if (!state.wavesurfer) return;
    const cur = state.wavesurfer.getCurrentTime();
    playTime.textContent = `${formatTime(cur)} / ${formatTime(state.durationSec)}`;
}

btnPlay.addEventListener("click", () => {
    if (!state.wavesurfer) return;
    state.wavesurfer.playPause();
});

// ---- 拆分点管理 ----

function resetSplits() {
    state.splits = [];
    segmentList.innerHTML = "";
}

function findSplitNeighbors(t, excludeId = null) {
    // 返回 t 在已有拆分点中的左右邻居时间，用于范围限制
    let prev = 0;
    let next = state.durationSec;
    for (const s of state.splits) {
        if (s.id === excludeId) continue;
        if (s.time < t && s.time > prev) prev = s.time;
        if (s.time > t && s.time < next) next = s.time;
    }
    return { prev, next };
}

function addSplitPoint(t) {
    if (t <= MIN_GAP_SEC || t >= state.durationSec - MIN_GAP_SEC) {
        setStatus("拆分点不能太靠近音频起止", "err");
        return;
    }
    // 与已有拆分点过近则忽略
    for (const s of state.splits) {
        if (Math.abs(s.time - t) < MIN_GAP_SEC) {
            setStatus("拆分点之间至少要相距 " + MIN_GAP_SEC + " 秒", "err");
            return;
        }
    }
    const region = state.regionsPlugin.addRegion({
        start: t,
        end: t,
        color: "rgba(217, 83, 79, 0.9)",
        drag: true,
        resize: false,
    });
    state.splits.push({ id: region.id, time: t, region });
    sortSplits();
    renderSegments();
    setStatus("");
}

function removeSplitPoint(id) {
    const idx = state.splits.findIndex((s) => s.id === id);
    if (idx === -1) return;
    state.silent = true;
    try {
        state.splits[idx].region.remove();
    } catch (_) {}
    state.silent = false;
    state.splits.splice(idx, 1);
    renderSegments();
}

function sortSplits() {
    state.splits.sort((a, b) => a.time - b.time);
}

function onMarkerDragged(region) {
    const item = state.splits.find((s) => s.id === region.id);
    if (!item) return;
    const { prev, next } = findSplitNeighbors(region.start, region.id);
    let t = region.start;
    // 限位
    const min = prev + MIN_GAP_SEC;
    const max = next - MIN_GAP_SEC;
    if (t < min || t > max) {
        t = Math.min(Math.max(t, min), max);
        state.silent = true;
        region.setOptions({ start: t, end: t });
        state.silent = false;
    }
    item.time = t;
    sortSplits();
    renderSegments();
}

// ---- 段列表渲染 ----

function getBoundaries() {
    return [0, ...state.splits.map((s) => s.time), state.durationSec];
}

function renderSegments() {
    segmentList.innerHTML = "";
    const bounds = getBoundaries();
    for (let i = 0; i < bounds.length - 1; i++) {
        const startSec = bounds[i];
        const endSec = bounds[i + 1];
        const row = document.createElement("div");
        row.className = "segment-row";

        const indexEl = document.createElement("span");
        indexEl.className = "segment-index";
        indexEl.textContent = `第 ${i + 1} 段`;
        row.appendChild(indexEl);

        // 起始时间输入（第 1 段固定为 0，不可编辑）
        const startInput = document.createElement("input");
        startInput.type = "text";
        startInput.value = formatTime(startSec);
        if (i === 0) {
            startInput.readOnly = true;
        } else {
            // 对应左边的拆分点
            const leftSplit = state.splits[i - 1];
            startInput.addEventListener("change", () => {
                applyBoundaryEdit(leftSplit.id, startInput.value);
            });
        }
        row.appendChild(startInput);

        const sep = document.createElement("span");
        sep.className = "sep";
        sep.textContent = "~";
        row.appendChild(sep);

        // 结束时间输入（最后一段固定为总时长，不可编辑）
        const endInput = document.createElement("input");
        endInput.type = "text";
        endInput.value = formatTime(endSec);
        if (i === bounds.length - 2) {
            endInput.readOnly = true;
        } else {
            const rightSplit = state.splits[i];
            endInput.addEventListener("change", () => {
                applyBoundaryEdit(rightSplit.id, endInput.value);
            });
        }
        row.appendChild(endInput);

        // 删除按钮：删除该段对应的"右边"拆分点（最后一段则删左边）
        const delBtn = document.createElement("button");
        delBtn.className = "del-btn";
        delBtn.textContent = "删除";
        const isOnlySegment = state.splits.length === 0;
        if (isOnlySegment) {
            delBtn.disabled = true;
            delBtn.title = "没有拆分点可删除";
        } else {
            delBtn.addEventListener("click", () => {
                const splitToRemove =
                    i < state.splits.length ? state.splits[i] : state.splits[i - 1];
                removeSplitPoint(splitToRemove.id);
            });
        }
        row.appendChild(delBtn);

        segmentList.appendChild(row);
    }
}

function applyBoundaryEdit(splitId, text) {
    const item = state.splits.find((s) => s.id === splitId);
    if (!item) return;
    const v = parseTime(text);
    if (Number.isNaN(v)) {
        setStatus("时间格式错误：" + text, "err");
        renderSegments();
        return;
    }
    const { prev, next } = findSplitNeighbors(item.time, splitId);
    const min = prev + MIN_GAP_SEC;
    const max = next - MIN_GAP_SEC;
    if (v < min || v > max) {
        setStatus(
            `时间需在 ${formatTime(min)} ~ ${formatTime(max)} 之间`,
            "err"
        );
        renderSegments();
        return;
    }
    state.silent = true;
    item.region.setOptions({ start: v, end: v });
    state.silent = false;
    item.time = v;
    sortSplits();
    renderSegments();
    setStatus("");
}

// ---- 拆分（本地 FFmpeg.wasm） ----

// 首次加载 FFmpeg.wasm core(~30MB),后续复用。
//
// v0.12 + 纯 CDN 加载有两个坑:
// 1) Worker constructor 不允许跨域,默认从 unpkg 加载 worker.js 会抛 SecurityError
//    → worker 脚本本地化(frontend/vendor/ffmpeg-worker.js),通过 classWorkerURL 覆盖
// 2) v0.12 worker 用 `{ type: "module" }` 启动,module worker 里 importScripts 不工作,
//    fallback 是 `import(coreURL)`,但 UMD 版 ffmpeg-core 没有 ESM default export
//    → coreURL/wasmURL 必须指向 ESM 版(/dist/esm/...),让 fallback 的 dynamic import 走通
//
// 这两个文件加起来 ~30MB,Service Worker 部署后会被一并缓存,二次启动秒开。
async function ensureFFmpeg() {
    if (state.ffmpeg) return state.ffmpeg;
    if (state.ffmpegLoading) return state.ffmpegLoading;
    state.ffmpegLoading = (async () => {
        const { FFmpeg } = window.FFmpegWASM;
        const coreBase = "https://unpkg.com/@ffmpeg/core@0.12.6/dist/esm";
        const ffmpeg = new FFmpeg();
        await ffmpeg.load({
            coreURL: `${coreBase}/ffmpeg-core.js`,
            wasmURL: `${coreBase}/ffmpeg-core.wasm`,
            classWorkerURL: new URL(
                "vendor/ffmpeg-worker.js",
                window.location.href
            ).toString(),
        });
        state.ffmpeg = ffmpeg;
        return ffmpeg;
    })();
    return state.ffmpegLoading;
}

function resetProgressUI() {
    progressSection.hidden = false;
    setProgress(0, "准备中...");
}

function setProgress(percent, text) {
    const p = Math.max(0, Math.min(100, Math.round(percent)));
    progressBar.value = p;
    progressPercent.textContent = p + "%";
    if (text !== undefined) progressText.textContent = text;
}

function progressForSegment(index, total) {
    // 10% (加载完成) → 100% 之间均匀分配
    return 10 + (index / total) * 90;
}

function handleSplitEvent(event, ctx) {
    switch (event.type) {
        case "start":
            ctx.total = event.total_segments;
            setProgress(0, "准备中...");
            break;
        case "loading":
            setProgress(5, "加载音频中...");
            break;
        case "loaded":
            setProgress(10, "音频加载完成");
            break;
        case "segment":
            setProgress(
                progressForSegment(event.index, event.total),
                `正在导出第 ${event.index}/${event.total} 段...`
            );
            break;
        case "done":
            setProgress(100, "拆分完成");
            showDownloadList(event.files);
            setStatus(
                `拆分完成，共 ${event.files.length} 个文件，请点击下方按钮下载`,
                "ok"
            );
            break;
        case "error":
            setProgress(progressBar.value, "出错：" + event.detail);
            setStatus("拆分失败: " + event.detail, "err");
            break;
    }
}

btnSplit.addEventListener("click", async () => {
    if (!state.audioFile) {
        setStatus("请先选择音频文件", "err");
        return;
    }
    const bounds = getBoundaries();
    const segments = [];
    for (let i = 0; i < bounds.length - 1; i++) {
        segments.push({ start: bounds[i], end: bounds[i + 1] });
    }
    if (segments.length === 0) {
        setStatus("没有可拆分的段", "err");
        return;
    }
    // 本地校验:开始 < 结束(以前后端做,现在前端做)
    for (let i = 0; i < segments.length; i++) {
        const s = segments[i];
        if (s.start >= s.end) {
            setStatus(`第 ${i + 1} 段:开始时间必须小于结束时间`, "err");
            return;
        }
    }

    setStatus("");
    btnSplit.disabled = true;
    downloadSection.hidden = true;
    downloadList.innerHTML = "";
    resetProgressUI();

    const ctx = { total: 0 };
    try {
        handleSplitEvent({ type: "start", total_segments: segments.length }, ctx);
        // FFmpeg 首次会下 ~30MB(core+wasm),后续走 Service Worker 缓存
        if (!state.ffmpeg) {
            setProgress(2, "首次加载 FFmpeg(~30MB,后续启动会被缓存)...");
        }
        const ffmpeg = await ensureFFmpeg();
        handleSplitEvent({ type: "loading" }, ctx);
        // 把原始音频写入 wasm 文件系统;用 input.bin 让 ffmpeg 按内容嗅探格式
        const { fetchFile } = window.FFmpegUtil;
        await ffmpeg.writeFile("input.bin", await fetchFile(state.audioFile));
        handleSplitEvent({
            type: "loaded",
            duration_ms: Math.round(state.durationSec * 1000),
        }, ctx);
        // 逐段拆分(-c copy 流复制,不重编码,AAC 帧独立无需对齐关键帧)
        const files = [];
        for (let i = 0; i < segments.length; i++) {
            const { start, end } = segments[i];
            handleSplitEvent({
                type: "segment",
                index: i + 1,
                total: segments.length,
            }, ctx);
            const outName = `segment_${i + 1}.aac`;
            await ffmpeg.exec([
                "-ss", String(start),
                "-to", String(end),
                "-i", "input.bin",
                "-c", "copy",
                "-f", "adts",
                outName,
            ]);
            const data = await ffmpeg.readFile(outName);
            const blob = new Blob([data.buffer], { type: "audio/aac" });
            files.push({ name: outName, url: URL.createObjectURL(blob) });
            try { await ffmpeg.deleteFile(outName); } catch (_) {}
        }
        try { await ffmpeg.deleteFile("input.bin"); } catch (_) {}
        handleSplitEvent({ type: "done", files }, ctx);
    } catch (e) {
        console.error(e);
        handleSplitEvent({ type: "error", detail: e.message || String(e) }, ctx);
    } finally {
        btnSplit.disabled = false;
    }
});

// ---- 下载列表 ----

function showDownloadList(files) {
    // 进入新一轮拆分,清掉旧的 mini 实例,避免内存泄漏
    destroyAllMiniPlayers();
    downloadList.innerHTML = "";
    for (const f of files) {
        const row = document.createElement("div");
        row.className = "download-row";
        row.dataset.name = f.name;

        const head = document.createElement("div");
        head.className = "download-row-head";

        const nameEl = document.createElement("span");
        nameEl.className = "download-name";
        nameEl.textContent = f.name;
        head.appendChild(nameEl);

        const timeEl = document.createElement("span");
        timeEl.className = "mini-time muted";
        timeEl.textContent = "00:00 / 00:00";
        timeEl.hidden = true;
        head.appendChild(timeEl);

        const playBtn = document.createElement("button");
        playBtn.className = "mini-play-btn";
        playBtn.textContent = "播放";
        playBtn.hidden = true;
        playBtn.disabled = true;
        head.appendChild(playBtn);

        const previewBtn = document.createElement("button");
        previewBtn.className = "preview-btn";
        previewBtn.textContent = "预览";
        previewBtn.addEventListener("click", () => togglePreview(row, f));
        head.appendChild(previewBtn);

        const dlBtn = document.createElement("button");
        dlBtn.className = "download-btn";
        dlBtn.textContent = "下载";
        dlBtn.addEventListener("click", () => triggerDownload(f));
        head.appendChild(dlBtn);

        row.appendChild(head);

        const miniDiv = document.createElement("div");
        miniDiv.className = "mini-waveform";
        miniDiv.hidden = true;
        row.appendChild(miniDiv);

        downloadList.appendChild(row);
    }
    downloadSection.hidden = false;
}

function triggerDownload(file) {
    const a = document.createElement("a");
    a.href = file.url;
    a.download = file.name;
    document.body.appendChild(a);
    a.click();
    a.remove();
}

// ---- 下载列表内的预览(mini WaveSurfer) ----

function togglePreview(row, file) {
    const miniDiv = row.querySelector(".mini-waveform");
    const previewBtn = row.querySelector(".preview-btn");
    if (!row._ws) {
        // 首次:创建 mini 实例并展开
        miniDiv.hidden = false;
        previewBtn.textContent = "收起";
        createMiniPlayer(row, file);
        return;
    }
    // 已有实例,纯折叠/展开,不销毁(再次展开瞬时显示,无需重新 load)
    if (miniDiv.hidden) {
        miniDiv.hidden = false;
        previewBtn.textContent = "收起";
    } else {
        if (row._ws.isPlaying()) row._ws.pause();
        miniDiv.hidden = true;
        previewBtn.textContent = "预览";
    }
}

function createMiniPlayer(row, file) {
    const miniDiv = row.querySelector(".mini-waveform");
    const playBtn = row.querySelector(".mini-play-btn");
    const timeEl = row.querySelector(".mini-time");
    const ws = WaveSurfer.create({
        container: miniDiv,
        height: 60,
        waveColor: "#c8d6e5",
        progressColor: "#4a90d9",
        cursorColor: "#666",
        cursorWidth: 1,
        barWidth: 2,
        barGap: 1,
    });
    row._ws = ws;
    state.miniPlayers.push(ws);

    // v7 对部分 AAC/m4a 变体只触发 decode 或只触发 ready,双订阅兜底
    let unlocked = false;
    const unlock = () => {
        if (unlocked) return;
        unlocked = true;
        playBtn.hidden = false;
        playBtn.disabled = false;
        timeEl.hidden = false;
        timeEl.textContent = `${formatShort(0)} / ${formatShort(ws.getDuration())}`;
    };
    ws.on("ready", unlock);
    ws.on("decode", unlock);
    ws.on("play", () => {
        playBtn.textContent = "暂停";
        pauseOthers(ws);
    });
    ws.on("pause", () => {
        playBtn.textContent = "播放";
    });
    ws.on("finish", () => {
        playBtn.textContent = "播放";
    });
    ws.on("timeupdate", () => {
        timeEl.textContent =
            `${formatShort(ws.getCurrentTime())} / ${formatShort(ws.getDuration())}`;
    });
    ws.on("error", (err) => {
        console.error("mini WaveSurfer error:", err);
    });

    playBtn.addEventListener("click", () => ws.playPause());

    // 显式 load —— 漏掉这行会一直 disabled
    ws.load(file.url);
}

function pauseOthers(self) {
    state.miniPlayers.forEach((m) => {
        if (m !== self && m.isPlaying()) m.pause();
    });
    if (state.wavesurfer && state.wavesurfer.isPlaying()) {
        state.wavesurfer.pause();
    }
}

function destroyAllMiniPlayers() {
    for (const ws of state.miniPlayers) {
        try {
            ws.destroy();
        } catch (e) {
            console.warn("销毁 mini WaveSurfer 失败:", e);
        }
    }
    state.miniPlayers = [];
}

function formatShort(sec) {
    if (!Number.isFinite(sec) || sec < 0) sec = 0;
    const m = Math.floor(sec / 60);
    const s = Math.floor(sec % 60);
    return `${String(m).padStart(2, "0")}:${String(s).padStart(2, "0")}`;
}

// ---- PWA Service Worker 注册 ----

// Service Worker 负责把静态资源 + CDN(wavesurfer / ffmpeg core+wasm)缓存
// 到本地,首次联网完整加载后可离线运行。localhost 和 HTTPS 才会启用。
if ("serviceWorker" in navigator) {
    window.addEventListener("load", () => {
        navigator.serviceWorker
            .register("./sw.js")
            .catch((err) => console.error("Service Worker 注册失败:", err));
    });
}
