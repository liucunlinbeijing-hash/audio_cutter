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
├── frontend/                # ★ 部署根目录(GitHub Pages 指向这里即可)
│   ├── index.html           # 单页 UI(CDN 引入 WaveSurfer + FFmpeg.wasm)
│   ├── app.js               # WaveSurfer Region 管理、点击切分、FFmpeg.wasm 拆分、下载列表 + 预览
│   ├── style.css
│   ├── manifest.json        # PWA manifest(name/icons/standalone)
│   ├── sw.js                # Service Worker(离线缓存核心 + CDN 资源)
│   ├── icons/               # 主屏图标 192/512(占位,可替换)
│   └── vendor/              # 本地化的 FFmpeg.wasm worker 脚本(绕 Worker 跨域)
└── tests/
    ├── e2e_test.py          # Playwright 端到端测试脚本(16 个场景)
    └── TEST_STANDARD.md     # 测试标准与执行流程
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

## 安装到手机(PWA)

工具支持以 **PWA(渐进式 Web 应用)**方式装到手机主屏,无需 App Store,跨 iOS / Android / 桌面一份代码,装好后无地址栏,看起来像原生 App。所有处理仍然在浏览器内本地完成,文件不离开设备。

### 第一步:部署到 GitHub Pages

PWA 要求 HTTPS,本地 `localhost` 之外**必须用 HTTPS 部署**才能在手机上"添加到主屏幕"。本仓库已经配好 GitHub Actions(`.github/workflows/deploy.yml`),只需推送即自动部署:

1. 把本仓库推到你的 GitHub:
   ```bash
   gh repo create audio_cutter --public --source=. --remote=origin --push
   ```
   (或在 GitHub 网页新建仓库,然后 `git remote add origin ... && git push -u origin main`)
2. **首次**只需进入 GitHub 仓库网页 → Settings → Pages → Source 选 `GitHub Actions`(也可以由 Actions 首次跑时自动启用)
3. 每次 `git push` 到 `main` 后,Actions workflow 会自动把 `frontend/` 打包部署到 Pages,1-2 分钟后页面 Settings → Pages 顶部会显示 `Your site is live at https://<your-user>.github.io/audio_cutter/`

> Pages 原生只支持把仓库根目录或 `/docs` 部署为站点,**不能指向任意子目录**;所以本项目用 GitHub Actions 自定义 workflow(把 `frontend/` 作为 artifact 上传后 deploy)。这是 2024+ 官方推荐的部署形态。

### 第二步:手机安装

**Android Chrome**:
1. 用手机 Chrome 打开上面那个 HTTPS 地址
2. 浏览器底部/菜单会自动弹出"安装应用"或"添加到主屏幕"
3. 点击安装,主屏多出一个图标,打开后无地址栏

**iOS Safari**:
1. 用手机 Safari 打开上面那个 HTTPS 地址(**必须 Safari,Chrome iOS 版不支持安装**)
2. 点底部分享按钮(方框+向上箭头)
3. 列表里选"添加到主屏幕" → 改个名字 → "添加"
4. 主屏多出一个图标,打开后无地址栏

### 离线说明

首次联网完整加载后(完成一次拆分让 Service Worker 缓存住 FFmpeg core + wasm),后续即使断网也能完整使用 —— 选文件、拆分、预览、下载全部走本地缓存。

> 想换图标:替换 `frontend/icons/icon-192.png` 和 `icon-512.png` 即可,目前是占位"波形+剪刀"图案。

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
- WaveSurfer + FFmpeg 资源通过 CDN 加载,首次需联网,后续由 Service Worker(`frontend/sw.js`)缓存,可离线运行
- FFmpeg.wasm v0.12 UMD + 纯 CDN 加载有两个坑:Worker constructor 跨域会抛 SecurityError,且 module worker 里 `importScripts` 对 UMD core 失败。解法是 worker 脚本本地化(`vendor/ffmpeg-worker.js`)+ coreURL 用 ESM 版本
