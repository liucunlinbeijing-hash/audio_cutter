# 音频剪辑工具

一个本地运行的 Web 音频剪辑工具：把 AAC / m4a 音频按指定时间段拆成多段，输出 AAC 文件。

启动后会自动打开浏览器，所有操作（波形预览、播放、点击切分、拖拽调整、下载）都在网页上完成。

## 功能

- 上传 AAC / m4a 音频，前端显示完整波形
- 播放 / 暂停，点击波形跳转播放位置
- **点击波形** = 在该位置添加拆分点；N 个拆分点把音频划分为 N+1 段
- **拖拽红色竖线**调整拆分位置；段时间输入框双向同步
- 直接编辑段时间输入框（支持 `mm:ss` 或纯秒数），自动联动相邻段
- 删除拆分点 = 把该段并入相邻段
- 段独立下载：下载列表展示在页面上，用户点击具体文件触发下载（不自动弹下载框）
- 下载前可在列表内**预览波形并试听**：点击波形跳转，同一时刻只播放一段（自动暂停其它段与主波形）

## 架构

| 角色 | 技术 |
|---|---|
| 后端 | FastAPI + uvicorn（本地 127.0.0.1:8765） |
| 前端 | 原生 HTML/JS + [WaveSurfer.js v7](https://wavesurfer.xyz/) (CDN) |
| 音频处理 | pydub + ffmpeg |
| 部署形态 | 单进程；FastAPI 同时 serve API 和静态前端 |

后端只承担"上传→解码→拆分→输出"四件事，所有交互全在浏览器里。

## 项目结构

```
audio_cutter/
├── main.py                 # 入口：清理过期 session → 启 uvicorn → 自动开浏览器
├── requirements.txt        # Python 依赖
├── README.md               # 本文件
├── backend/
│   ├── __init__.py
│   ├── app.py              # FastAPI 路由：upload / audio / split / download + 静态资源挂载
│   ├── audio.py            # pydub 音频加载、拆分、zip 打包（不依赖 FastAPI 的纯函数）
│   └── storage.py          # 临时目录管理（session 隔离 + 启动时清理过期 session）
├── frontend/
│   ├── index.html          # 单页 UI
│   ├── app.js              # 上传、WaveSurfer Region 管理、点击切分、下载列表
│   └── style.css
└── tests/
    ├── e2e_test.py         # Playwright 端到端测试脚本（15 个场景）
    └── TEST_STANDARD.md    # 测试标准与执行流程
```

运行期会产生：
- `.tmp/<session_id>/`：用户上传的音频和拆分输出，启动时清理 1 小时前的 session
- `tests/artifacts/`：测试运行的截图、console / network 日志

## 环境要求

- Python 3.9+
- ffmpeg（建议 8.x；用 `ffmpeg -version` 确认在 PATH 中可调用）
- macOS / Linux / Windows 均可（开发与测试在 macOS arm64 验证过）

## 安装

```bash
# 1. 创建并激活虚拟环境（可选但推荐）
python3 -m venv .venv
source .venv/bin/activate     # Windows: .venv\Scripts\activate

# 2. 安装依赖
pip install -r requirements.txt

# 3. 安装 ffmpeg（如未安装）
# macOS:
brew install ffmpeg
# Ubuntu/Debian:
sudo apt install ffmpeg
# Windows: 从 https://ffmpeg.org/download.html 下载，把 bin/ 加入 PATH
```

## 启动

```bash
python main.py
```

启动后会自动在默认浏览器打开 `http://127.0.0.1:8765`。如果没自动打开，手动访问即可。

终止：在终端按 `Ctrl+C`。

## 使用流程

1. 点"选择音频文件"→ 选 .aac / .m4a → 等波形渲染（页面下方状态栏会显示"音频加载成功"）
2. 在波形上**点击任意位置** → 出现一条红色竖线，下方"拆分结果预览"自动列出新一段
3. 重复点击添加更多拆分点（任意两个拆分点之间至少 0.2 秒间隔）
4. 拖动红色竖线、或直接编辑下方输入框，都可以调整段边界
5. 单击"播放" / "暂停"控制播放；点击波形也会跳转播放位置
6. 点"开始拆分"，等下载列表生成
7. 下方出现"下载列表"，**点每行的"下载"按钮**才会触发浏览器下载
8. 想先听一下再决定是否下载：点"预览"，下方展开 mini 波形，点"播放"试听；点击波形任意位置可跳转

## HTTP API（如果想脚本化调用）

| 方法 | 路径 | 用途 |
|---|---|---|
| `POST` | `/api/upload` | multipart 上传音频，返回 `{session_id, duration_ms, audio_url}` |
| `GET`  | `/api/audio/{session_id}` | 取上传的原音频（自动识别 MIME） |
| `POST` | `/api/split` | body: `{session_id, segments:[{start,end},...]}`，**响应为 NDJSON 流**（`application/x-ndjson`）：依次推送 `start / loading / loaded / segment / done / error` 事件，最后一条 `done` 含 `files:[{name,url},...]` |
| `GET`  | `/api/download/{session_id}/{filename}` | 下载拆分输出 |

时间参数统一用浮点秒。

## 测试

详见 [`tests/TEST_STANDARD.md`](tests/TEST_STANDARD.md)。一键回归：

```bash
./.venv/bin/python tests/e2e_test.py            # 可见模式
HEADLESS=1 ./.venv/bin/python tests/e2e_test.py  # 无头模式
```

## 已知限制

- 仅支持单机本地运行，无认证（`/api/audio/{id}` 任何人猜到 session_id 都能取）
- 不做并发拆分进度推送（任务发起后同步等结果）
- 输出格式固定 AAC（pydub `format="adts"`，新版 ffmpeg 不再支持裸 `aac` muxer）
- 浏览器侧的 m4a / AAC 解码取决于浏览器内置解码器，Chromium/Safari 都支持，Firefox 部分变体不支持

## 技术备注

- 后端 `/api/audio/{id}` 会**按文件头探测 MIME**（`audio/mp4` vs `audio/aac` vs `audio/mpeg` vs `audio/wav`），不能简单按 `.aac` 后缀返回 `audio/aac` —— 否则上传的 m4a 容器会被浏览器按 ADTS 解码而失败
- AAC 输出用 ffmpeg 的 `adts` muxer，不要用 `aac`（已被 ffmpeg 8.x 移除）
- 前端通过 CDN 加载 WaveSurfer.js，首次运行需要网络访问 `unpkg.com`
