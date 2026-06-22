# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What this is

A **fully client-side** audio cutter (音频剪辑工具). It loads an AAC / m4a file, shows its waveform, lets the user place split points by clicking the waveform, then cuts the file into N+1 segments using FFmpeg.wasm. Output is AAC (ADTS). **There is no backend** — decode, waveform, split, preview, and download all happen inside the browser tab; files never leave the device. It is packaged as a PWA (installable, offline-capable). UI strings, comments, and docs are in Chinese.

## Commands

Local dev server (localhost counts as a Secure Context, so Service Worker + large file reads work):

```bash
python3 -m http.server 8765 --directory frontend
# then open http://127.0.0.1:8765
```

Run the end-to-end test suite (Playwright-driven Chromium, 16 scenarios — this is the **only** test suite):

```bash
./.venv/bin/python tests/e2e_test.py            # visible browser
HEADLESS=1 ./.venv/bin/python tests/e2e_test.py  # headless (CI)
```

One-time test deps + a `demo.aac` (~30MB, ~22 min, MP4 v2 container) in the repo root are required:

```bash
./.venv/bin/pip install playwright
./.venv/bin/playwright install chromium
```

There is no build step, no bundler, no lint config, and no package.json — `frontend/` is served as-is. All third-party JS (WaveSurfer v7, FFmpeg.wasm) loads from the unpkg CDN at runtime.

## Architecture

Everything lives in two places:

- **`frontend/`** — the deployable app. `index.html` is the single page; `app.js` (~700 lines) is the entire application logic; `style.css`, `manifest.json`, `sw.js`, `icons/`, `vendor/` support it.
- **`tests/`** — `e2e_test.py` (the suite) and `TEST_STANDARD.md` (the contract: scenario table, pass criteria, failure triage). Read `TEST_STANDARD.md` before changing tests or the cut pipeline.

### app.js core model

- A single `state` object holds everything: the main WaveSurfer instance, the Regions plugin, the `splits` array (`{ id, time, region }`, kept sorted by time), the lazily-loaded FFmpeg instance, the original `File` + its blob URL, and the list of mini-preview WaveSurfer instances.
- **Split points, not segments, are the source of truth.** N split points define N+1 segments. `getBoundaries()` derives segment edges as `[0, ...splitTimes, duration]`. The segment list UI, the time inputs, and the cut loop are all computed from this.
- **`state.silent`** is a reentrancy guard. Programmatic region edits (`setOptions`) fire `region-updated`; setting `state.silent = true` around them prevents the handler from re-processing its own change. When touching marker drag / boundary edit code, preserve this pattern or you get feedback loops.
- `MIN_GAP_SEC` (0.2s) is the minimum spacing enforced between split points and against the audio start/end.
- WaveSurfer is subscribed to **both** `decode` and `ready` (via an `unlock()` that runs once), because the browser fires only one or the other depending on the AAC/m4a variant. The same double-subscribe applies to mini preview players.
- A mini WaveSurfer instance **must** be explicitly `.load()`ed or it stays disabled forever — this was a real past bug, and test scenario #14 exists to guard it. Same for the main waveform's `.load()`.
- Playback is mutually exclusive: only one of {main waveform, any mini player} plays at a time. `pauseOthers()` / the `play` handlers enforce this.

### FFmpeg.wasm cutting (`ensureFFmpeg` + the split handler)

- The instance is loaded once on first cut (~30MB core + wasm). Two non-obvious workarounds, documented inline — **do not "simplify" them away**:
  1. The worker script is **vendored locally** at `frontend/vendor/ffmpeg-worker.js` and passed via `classWorkerURL`, because a cross-origin Worker constructor throws SecurityError.
  2. `coreURL` / `wasmURL` point at the **ESM** build (`/dist/esm/...`), because v0.12 starts the worker as a module worker where `importScripts` fails and the fallback `import(coreURL)` needs an ESM module.
- Cutting is lossless stream copy: `ffmpeg -ss S -to E -i input.bin -c copy -f adts segment_N.aac`. No re-encode (AAC frames are independently decodable, so cuts need not align to keyframes). Output muxer is `adts` because modern ffmpeg dropped the bare `aac` muxer. Input is written as `input.bin` so ffmpeg sniffs the format by content.
- Progress is reported through an internal event protocol (`start / loading / loaded / segment / done / error`) handled by `handleSplitEvent`. This protocol is a leftover from the old NDJSON-over-HTTP backend; it's now emitted locally but the UI dispatch is unchanged. Keep the event shape if you touch progress.

### PWA / offline (`sw.js` + `manifest.json`)

- Service Worker caching: **Network First** for navigations (always try for the latest HTML, fall back to cache offline), **Cache First** for static assets and CDN resources (including the ~30MB ffmpeg core, cached on first runtime fetch — not precached, to avoid stalling install).
- Bump `CACHE_NAME` in `sw.js` to force all clients to refresh the cache.
- The Service Worker only activates on `localhost` or HTTPS (Secure Context).

### Deployment

GitHub Actions (`.github/workflows/deploy.yml`) deploys `frontend/` to GitHub Pages on push to `main`. A custom workflow is required because Pages' built-in source only allows repo root or `/docs`, not the `/frontend` subdirectory.

## Testing conventions (from TEST_STANDARD.md)

- Any non-trivial change to `frontend/*` must pass all 16 scenarios before being reported done. Scenarios 1–12, 14, 15 are mandatory; 13 and 16 are best-effort (`skip` is not a failure).
- **Key regressions** to never break: #3 (no `/api/*` requests — proves the backend-free path), #4 (decode unlocks buttons + shows duration), #14 (mini waveform actually renders via explicit `load()`).
- Static checks (`node --check`, unit tests) are **not** a substitute for the e2e run — the documented lesson is that a frontend rewrite once passed every static check but the browser flow was broken (a missing `.load()` call). When in doubt, run the browser.
- Add a scenario by writing an `sN()` function and a `step(N, ...)` call in `e2e_test.py`'s `run(page)`, then adding a row to the scenario table in `TEST_STANDARD.md`.
