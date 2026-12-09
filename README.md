# pitwall-stream-kit

Tools for streaming the [PITWALL](https://pitwalls.vercel.app) community viewer to YouTube over
RTMP, and for capturing/re-rendering specific race moments at hero quality.

## Layout

- `server/` — drop these into the root of a checkout of
  [pitwall](https://github.com/absolutdiabolique/pitwall) (alongside its existing `static/`,
  `vendor/`, `server.py`, `race/`, `tests/` — these two files already live there too, kept here as
  a standalone copy for this streaming kit). `watch_server.py` imports the real
  backend (`server.py`, `race.setup`, `tests.support.inproc.InProcWorker`) and serves the real
  site's unmodified frontend, overriding only the three files under `watch_overrides/` to add:
  - a `v3.injectState()` / `v3.injectTrack()` API for re-rendering a saved moment later
  - six render-quality tiers, cheapest to most expensive: `?potato=1`, `?lowfx=1`, *(none = the
    live site's own default)*, `?minlight=1`, `?medlight=1`, `?fancylight=1`, `?ultra=1`
  - custom rendering amounts on top of (or instead of) any tier — `?px=`, `?shadow=`, `?exposure=`,
    `?sun=`, `?hemi=`, `?rim=`, `?bloom=`, `?envmap=` (numbers) and `?ao=`, `?dof=`, `?smaa=` (0/1)
    override that one dial regardless of tier, e.g. `?minlight=1&px=1.75&ao=0`. An explicit `?px=`
    or `?ao=` also pins the live viewer's adaptive quality governor, so it won't silently drift a
    deterministic capture away from the value you asked for.
  - `?nooverlay=1` to hide the broadcast HUD for clean captures
  - `?stream=1` render-cost trims meant for real-time capture, not the live viewer
  - Director/Lock camera modes and a "live" tower indicator

  Run it with `python3 watch_server.py`, then open `http://localhost:8732`.

- `scripts/` — Playwright + ffmpeg scripts that drive that server headlessly:
  - `stream_race.py` — live RTMP stream to YouTube (reads `YT_STREAM_KEY` from the environment,
    never hardcode a key)
  - `capture_and_render.py` — capture a fixed window at full quality, encode once to a local MP4
    (no live-pacing constraints, so it can use a slow/high-quality x264 preset)
  - `capture_hero_frame.py` — a single 4K still, no HUD, boosted lighting
  - `capture_20hz.py` / `capture_collisions.py` — capture *reproducible state* (camera transform +
    every car's exact position/rotation/color/livery, plus the live track geometry) at 20Hz over a
    window, so a specific moment can be re-rendered later at any quality/resolution — not just a
    flat pixel capture. `capture_collisions.py` additionally flags samples where the renderer's own
    director just logged a car-to-car contact event.
  - `render_from_state.py` — re-render one saved moment from either of the above at full quality.
    Injects the saved track geometry first (`v3.injectTrack`) before placing cars, since the live
    race may have moved to a different circuit since capture — rendering against whatever track is
    *currently* live would otherwise leave the saved car positions floating off the road.

## Setup

```bash
pip install -r requirements.txt
```

ffmpeg itself is not a system dependency — `imageio_ffmpeg` bundles a static binary.

## Usage

```bash
# 1. start the server (from the pitwall-main checkout root)
python3 watch_server.py

# 2. in another terminal, e.g. stream live to YouTube:
YT_STREAM_KEY=xxxx-xxxx-xxxx-xxxx-xxxx python3 scripts/stream_race.py

# or capture reproducible state for later re-rendering:
CAPTURE_SECONDS=30 RUN_DIR=./captures/race1 python3 scripts/capture_20hz.py
python3 scripts/render_from_state.py ./captures/race1/frame_0089.json ./hero.png
```

## Notes

- All capture/render scripts point at `http://localhost:8732` by default — run `watch_server.py`
  first.
- `render_from_state.py` looks for a `track.json` next to the state file (written automatically by
  the capture scripts) and injects it before placing cars. Without it, cars are positioned
  correctly but the track underneath may not match if the live race has since changed circuits.
- Headless Chromium is launched with `--use-gl=angle --use-angle=metal
  --ignore-gpu-blocklist --enable-gpu-rasterization --disable-gpu-sandbox` for GPU-accelerated
  rendering on macOS; adjust for other platforms.
