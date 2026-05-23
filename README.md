# 音频剪辑工具

一个**纯前端**的音频剪辑工具：把 AAC / m4a 音频按指定时间段拆成多段，输出 AAC 文件。

所有处理（解码、波形预览、拆分、下载、试听）全部在浏览器内完成 —— 没有后端、没有上传到任何服务器，文件不会离开你的设备。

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
| UI | 原生 HTML/JS + [WaveSurfer.js v7](https://wavesurfer.xyz/) (CDN) |
| 音频解码 | 浏览器原生（主波形） |
| 音频拆分 | [FFmpeg.wasm](https://ffmpegwasm.netlify.app/) (`-c copy` 流复制,无损快切) |
| 部署形态 | 纯静态文件，任意支持 HTTPS 的静态托管即可 |

没有后端进程，没有 session，没有数据库 —— 选好文件、点击拆分、下载，全程在浏览器标签页内。

## 项目结构

```
audio_cutter/
├── README.md
├── frontend/
│   ├── index.html          # 单页 UI（CDN 引入 WaveSurfer + FFmpeg.wasm）
│   ├── app.js              # WaveSurfer Region 管理、点击切分、FFmpeg.wasm 拆分、下载列表 + 预览
│   └── style.css
└── tests/
    ├── e2e_test.py         # Playwright 端到端测试脚本（16 个场景）
    └── TEST_STANDARD.md    # 测试标准与执行流程
```

运行期产物：
- `tests/artifacts/`：测试运行的截图、console / network 日志

## 环境要求

- 现代浏览器（Chrome 90+ / Safari 14+ / Edge / Firefox 90+）
- 任意能起静态 HTTP 服务的工具（仅用于本地开发）
- 部署到生产时只需任何静态托管，**必须 HTTPS**（Service Worker / 大文件读取需要 Secure Context）

## 本地运行

```bash
# Python 自带的静态服务器即可（用作开发服务器,localhost 算 Secure Context）
python3 -m http.server 8765 --directory frontend
```

浏览器打开 `http://127.0.0.1:8765`。终止：`Ctrl+C`。

或者用 `npx serve frontend/`、`npx http-server frontend/` 也行。

> 第一次点"开始拆分"会下载 FFmpeg.wasm core (~30MB),后续启动会被浏览器缓存（或 Service Worker 缓存,见后续阶段）。

## 使用流程

1. 点"选择音频文件"→ 选 .aac / .m4a → 等波形渲染（页面下方状态栏会显示"音频加载成功"）
2. 在波形上**点击任意位置** → 出现一条红色竖线，下方"拆分结果预览"自动列出新一段
3. 重复点击添加更多拆分点（任意两个拆分点之间至少 0.2 秒间隔）
4. 拖动红色竖线、或直接编辑下方输入框，都可以调整段边界
5. 单击"播放" / "暂停"控制播放；点击波形也会跳转播放位置
6. 点"开始拆分"，等下载列表生成
7. 下方出现"下载列表"，**点每行的"下载"按钮**才会触发浏览器下载
8. 想先听一下再决定是否下载：点"预览"，下方展开 mini 波形，点"播放"试听；点击波形任意位置可跳转

## 测试

详见 [`tests/TEST_STANDARD.md`](tests/TEST_STANDARD.md)。一键回归：

```bash
./.venv/bin/python tests/e2e_test.py            # 可见模式
HEADLESS=1 ./.venv/bin/python tests/e2e_test.py  # 无头模式
```

## 已知限制

- 浏览器侧的 m4a / AAC 解码取决于浏览器内置解码器，Chromium/Safari 都支持，Firefox 部分变体不支持
- FFmpeg.wasm 首次加载 ~30MB，受网络速度影响（unpkg CDN）
- 大文件性能受限于浏览器单线程（单线程 wasm 版本，避免 COOP/COEP headers 依赖）；建议 < 200MB

## 技术备注

- 主波形用浏览器原生解码 `URL.createObjectURL(file)`，依赖 MediaSource 自动嗅探格式
- 拆分用 FFmpeg.wasm 的 `-c copy` 流复制（不重编码），AAC 帧独立可解码，切点无需对齐关键帧
- 输出格式固定 AAC ADTS（`-f adts`，新版 ffmpeg 不再支持裸 `aac` muxer）
- WaveSurfer + FFmpeg 资源通过 CDN 加载，首次需联网（后续会接 Service Worker 离线缓存）
