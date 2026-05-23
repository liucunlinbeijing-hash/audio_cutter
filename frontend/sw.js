// Service Worker —— 让 PWA 在首次联网后可离线运行。
//
// 缓存策略:
// - 导航请求(HTML):Network First,失败回缓存。保证用户能拿到最新版本,
//   网络挂了仍能进入应用
// - 静态资源(JS/CSS/PNG/wasm/unpkg CDN):Cache First,首次 fetch 后入库,
//   离线也能用
//
// 缓存名带版本号,改 CACHE_NAME 即可强制更新所有客户端

const CACHE_NAME = "audio-cutter-v1";

// 预缓存:仅本地小文件,确保安装即可离线进入页面;
// CDN 大资源(ffmpeg-core.wasm ~30MB、wavesurfer)由 runtime fetch 时缓存,
// 避免 install 阶段卡住或整体失败
const PRECACHE = [
    "./",
    "./index.html",
    "./app.js",
    "./style.css",
    "./manifest.json",
    "./icons/icon-192.png",
    "./icons/icon-512.png",
    "./vendor/ffmpeg-worker.js",
];

self.addEventListener("install", (event) => {
    event.waitUntil(
        caches.open(CACHE_NAME).then((cache) => cache.addAll(PRECACHE))
    );
    self.skipWaiting();
});

self.addEventListener("activate", (event) => {
    event.waitUntil(
        caches
            .keys()
            .then((names) =>
                Promise.all(
                    names
                        .filter((n) => n !== CACHE_NAME)
                        .map((n) => caches.delete(n))
                )
            )
            .then(() => self.clients.claim())
    );
});

self.addEventListener("fetch", (event) => {
    if (event.request.method !== "GET") return;

    // 导航请求(打开主屏图标 / 刷新):Network First
    if (event.request.mode === "navigate") {
        event.respondWith(
            fetch(event.request)
                .then((resp) => {
                    const clone = resp.clone();
                    caches.open(CACHE_NAME).then((c) => c.put(event.request, clone));
                    return resp;
                })
                .catch(() =>
                    caches.match(event.request).then((c) => c || caches.match("./"))
                )
        );
        return;
    }

    // 静态资源 / CDN:Cache First
    event.respondWith(
        caches.match(event.request).then((cached) => {
            if (cached) return cached;
            return fetch(event.request)
                .then((resp) => {
                    // 只缓存成功响应,避免把 404/500 入库
                    if (resp && resp.ok) {
                        const clone = resp.clone();
                        caches
                            .open(CACHE_NAME)
                            .then((c) => c.put(event.request, clone));
                    }
                    return resp;
                })
                .catch(() => cached);
        })
    );
});
