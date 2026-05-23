# 测试标准 — 音频剪辑工具

本文件描述本项目唯一一套测试（端到端可用性测试）的执行流程和判定标准。任何对前端或后端的非平凡改动，都应该按本流程跑一遍 `tests/e2e_test.py`，**全部 16 个场景通过**才算可发布（含 2 个 best-effort 场景，`skip` 不算失败）。

## 测试范围

- 用 Playwright 驱动 Chromium，模拟用户完整操作（选文件 → 切分 → 下载 → 预览）
- 覆盖纯前端 PWA 路径(无后端调用)、WaveSurfer 解码、FFmpeg.wasm 拆分、段编辑、播放控制、下载列表内 mini 波形预览
- **不覆盖**：音频是否真实出声、跨浏览器兼容、性能基准

## 前置条件

1. **依赖已安装**（一次性，约 150MB Chromium 下载）
   ```bash
   ./.venv/bin/pip install playwright
   ./.venv/bin/playwright install chromium
   ```
2. **测试输入文件**：项目根目录下必须有 `demo.aac`（30MB 左右，~22 分钟，MP4 v2 容器）
3. **8765 端口空闲**：测试脚本会启动 `python -m http.server 8765 --directory frontend`，端口冲突时会失败
4. **联网**：FFmpeg.wasm core + WaveSurfer 通过 CDN 加载;Service Worker 部署后会缓存(测试环境无 SW)

## 执行方式

```bash
# 可见模式（默认）—— 能看到浏览器窗口动作
./.venv/bin/python tests/e2e_test.py

# 无头模式 —— CI / 服务器场景
HEADLESS=1 ./.venv/bin/python tests/e2e_test.py
```

脚本会：
1. `pkill` 任何残留的 `python -m http.server 8765` 进程
2. 启动 `python -m http.server 8765 --directory frontend`，等 `http://127.0.0.1:8765/` 返回 200
3. 启动 Chromium、运行 16 个测试场景
4. 写产物到 `tests/artifacts/`
5. 关闭浏览器、杀掉 server
6. 终端打印 PASS/FAIL 摘要，退出码 0=全过 / 1=有失败

## 测试场景与通过判定

| # | 场景 | 关键判定 |
|---|---|---|
| 1 | 页面加载 | 标题含"音频剪辑"；"开始拆分" 按钮初始 disabled |
| 2 | 选择 demo.aac（本地处理） | 选择文件后 `#file-name` 显示文件名 |
| 3 | **无 /api/ 请求(关键回归)** | network.log 内无任何 `/api/*` 请求 —— 验证 PWA 完全去后端化路径正常 |
| 4 | **解码完成 → 按钮解锁 + 时长（关键回归）** | 30 秒内 `#btn-play` 不再 disabled；`#file-duration` 显示"时长: mm:ss.xx" |
| 5 | 点击波形添加 3 个拆分点 | 在 25%、50%、75% 位置点击后，段列表出现 4 行 |
| 6 | 段时间合理 | 首段 start=`00:00.00`、末段 end ≈ 总时长；段时间整体升序 |
| 7 | 编辑时间输入双向同步 | 改第 2 段 end → 第 3 段 start 自动同步为相同值 |
| 8 | 删除一段 | 段数 -1，序号从"第 1 段"重新编号 |
| 9 | 播放 | 点"播放" 2 秒后按钮文字变"暂停"，`#play-time` 数值递增 |
| 10 | 暂停 | 再次点击按钮文字回到"播放" |
| 11 | 本地拆分（FFmpeg.wasm） | 点开始拆分后,进度条 240 秒内到达 100%（含首次 wasm 加载时间）；下载列表行数 == 段数 |
| 12 | 单文件下载 | 浏览器收到 download；保存到 artifacts，size > 0 |
| 13 | 拖动 marker（best-effort） | 拖动后段时间发生变化；selector 失配时显示 `skip` 不算失败 |
| 14 | **预览展开 + mini 波形渲染（关键回归）** | 点首行 `.preview-btn`，`.mini-waveform` hidden 变 false 且容器内出现 `<canvas>`；`mini-play-btn` 30 秒内解锁 |
| 15 | **mini 播放 / 暂停** | 点 `mini-play-btn` → 文字变"暂停" → 再点变"播放" |
| 16 | mini 播放互斥（best-effort） | 第 1 行播放中，展开并点第 2 行 mini-play-btn → 第 1 行 `mini-play-btn` 自动变回"播放" |

**架构说明**：自 2026-05 PWA 改造起,后端整体移除,所有处理在浏览器内完成。拆分进度事件协议(`start/loading/loaded/segment/done/error`)继续保留,但来源从 NDJSON HTTP 流改为前端本地 emit,UI 处理逻辑不变。

**判定原则**：
- 任一关键场景（1-12、14、15）失败 → 整次测试 FAIL
- 场景 13、16 是 best-effort，`skip` 不视为失败
- 关键回归（# 3、# 4、# 14）失败必须先修复后再继续别的改动 —— # 14 验证 mini-WaveSurfer 实例被显式 `load()` 触发渲染（吸取主波形漏 `wavesurfer.load()` 的历史教训）

## 产物

`tests/artifacts/`（每次运行覆盖式重建）：

| 文件 | 内容 |
|---|---|
| `step{N}.png` | 每个场景的截图（成功执行后） |
| `step{N}-error.png` | 失败时多截一张 |
| `console.log` | 浏览器所有 console 输出 + pageerror（**失败时第一时间看这个**） |
| `network.log` | 所有 HTTP 请求的 `METHOD URL status Content-Type` |
| `single_segment_*.aac` | 场景 12 实际下载到的文件 |

## 失败排查指引

| 失败场景 | 第一怀疑点 | 排查命令 |
|---|---|---|
| 1 | server 没起来 / 端口冲突 | `lsof -i :8765`、`pkill -f "http.server 8765"` |
| 2 | demo.aac 缺失 / fileInput change handler 未触发 | `ls demo.aac`、`console.log` 搜 JS 异常 |
| 3 | 出现 `/api/*` 请求 | grep `app.js` 是否还有 `fetch("/api/`,确认前端去后端化干净 |
| 4 | 浏览器解码挂住 / 前端没调 `wavesurfer.load()` | `console.log` 搜 `[diag]`、`error`；用 `grep state.wavesurfer.load frontend/app.js` 确认调用还在 |
| 5-8 | WaveSurfer click/Region 事件没绑或参数变了 | 浏览器开发者工具手动重放，对比 `frontend/app.js` 的事件订阅 |
| 9-10 | 播放回调 / `#play-time` 更新缺失 | 看 `timeupdate` 事件订阅 |
| 11 | FFmpeg.wasm 加载失败 / exec 异常 | `console.log` 搜 ffmpeg 报错;检查 CDN 是否可达(`curl -I https://unpkg.com/@ffmpeg/core@0.12.6/...`) |
| 12 | Blob URL 下载失败 | 检查 `triggerDownload` 函数和 file.url 是否为 `blob:` |
| 13 | marker selector 失效 | 升级 WaveSurfer 版本时，DOM 结构可能变化，更新 `[part='region']` 选择器 |
| 14 | mini 波形不渲染 | `console.log` 搜 WaveSurfer error；用 `grep "ws.load(file.url)" frontend/app.js` 确认 `createMiniPlayer` 还在显式 load |
| 15 | mini 播放按钮不响应 | 检查 `ws.on("play"/"pause")` 订阅、`mini-play-btn` click 绑定 |
| 16 | 互斥未触发 | 检查 `pauseOthers()` 是否在 mini 的 `play` 事件回调内被调用 |

## 增加新场景

修改 `tests/e2e_test.py` 的 `run(page)` 函数：

1. 写一个内部函数 `def sN(): ...` 返回简短描述或抛 `AssertionError`
2. 加 `step(N, "场景名", page, sN)`
3. 在本文件场景表里加一行
4. 跑一次确认新增场景能稳定通过

## 何时该跑

- **必须跑**：任何 `frontend/*`、`backend/*` 的非平凡改动后，**在汇报完成之前**
- **必须跑**：升级 ffmpeg / pydub / FastAPI / WaveSurfer 版本后
- **建议跑**：合并外部代码前后；切分支前

## 节奏建议

- 一次完整跑约 90–180 秒（FFmpeg.wasm 首次加载约 5–30 秒,后续可走浏览器缓存）
- 失败时**先看 `console.log` 和失败步骤的截图**，多数能直接定位
- 不要靠 `node --check`、单元测试代替本套 e2e —— 历史教训：前端 rewrite 漏调用，所有静态检查都过，但浏览器流程就是不通
