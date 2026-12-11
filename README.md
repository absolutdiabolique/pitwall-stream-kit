# pitwall-stream-kit

Tools for streaming the [PITWALL](https://pitwalls.vercel.app) community viewer to YouTube over
RTMP, and for capturing/re-rendering specific race moments at hero quality.

## Layout

- `server/` — the dependency these scripts need to have something to connect to. Drop it into the
  root of a checkout of [pitwall](https://github.com/absolutdiabolique/pitwall) (alongside its
  existing `static/`, `vendor/`, `server.py`, `race/`, `tests/` — these two files already live
  there too, kept here as a standalone copy for this kit). `watch_server.py` imports the real
  backend (`server.py`, `race.setup`, `tests.support.inproc.InProcWorker`) and serves the real
  site's unmodified frontend, overriding only the files under `watch_overrides/` (the viewer, its boot script, the broadcast overlay, and `photoreal.js`) to add:
  - a `v3.injectState()` / `v3.injectTrack()` API for re-rendering a saved moment later, plus
    `v3.injectTestFrame()` for a synthesized one (see `render_test_frame.py` below)
  - six render-quality tiers, cheapest to most expensive: `?potato=1`, `?lowfx=1`, *(none = the
    live site's own default)*, `?minlight=1`, `?medlight=1`, `?fancylight=1`, `?ultra=1`
  - `?photo=1`, a photorealistic tier that sits beside the lighting ladder rather than on it: PBR
    grass / asphalt / gravel built from procedural blade and aggregate textures (sampled in world
    space with warped, rotated layers so the tiles never visibly repeat), leaf-card broadleaf and
    spruce trees with swaying foliage, volume-shaded crowns and light transmission (near/far crown
    LOD), a sky environment with ground bounce, AgX tone mapping with a restrained grade (less
    saturation, bloom, vignette), a higher late-afternoon sun, metallic-lacquer car paint, sponsor
    boards that read correctly from behind, and camera motion blur. The motion blur is derived from
    a real shutter time and exempts the followed car, so a panned shot streaks the verge and keeps
    the car sharp. It costs about what `?ultra=1` does at equal `px`/`ao`. Extra dials: `?mblur=` (shutter, ms,
    default 3), `?mb=0` (motion blur off), `?grain=`, `?sat=`, `?trees=` (density multiplier),
    `?grass=0` (no blade grass), `?grassd=` (blade density multiplier, default 1).
    Suggested for a live stream: `?stream=1&photo=1&px=1.5&ao=0&smaa=1&grain=0&mb=0` with
    `STREAM_SIZE=1920x1080 STREAM_BITRATE=12000` (see Usage). That held a steady 30 fps on an Apple M6
    at about 8 Mbps actual. Each switch is there for a reason found in test streams: motion blur
    smeared the background and the followed car, and after encoding the stream looked like a soft
    recording; AO cut the photo tier from ~95 to ~60 fps at 1080p for little visible gain; film grain
    is noise the encoder has to spend bits on (a small effect); SMAA calms the shimmer of fine
    asphalt and grass detail. `?photo=1&px=1.5&ao=1&mb=0`
    for stills; add `&px=2` or higher on a stronger GPU.
    The photo tier also grows real blade grass around the camera (about 500,000 blades in two rings,
    one draw per visible tile, nothing on the CPU per frame). It follows the approach of the
    [cortiz2894/stylized-components](https://github.com/cortiz2894/stylized-components) GrassField (MIT):
    one opaque instanced strip mesh, wind and bend done in the vertex shader, and a ground that shares
    the blades' colour so the base of each blade matches the turf under it. Differences, because a
    race circuit is kilometres across rather than a patch: the blades have no stored position (the
    shader wraps a repeating lattice around the camera), the far ring thins out and gets wider
    blades to keep coverage constant while it fades into the ground texture, and a camera-centred
    top-down mask of the asphalt, kerbs, runoff, gravel and pit lane keeps blades off the road. On a
    1080p frozen frame it adds roughly 0.5 to 1.1 ms of GPU time at `px=1`, and `?grassd=0.5` about halves that.
    The track, runoff strips and pit lane are packed aggregate: 5-20 mm stones in a dark binder, with a
    matching height map so the stones catch a low sun. Laid over that in world space (so nothing
    repeats) is what a real circuit surface has: joints and slight tone steps between paving passes,
    an occasional repair patch, cracks, dust at the edges, rubber crumbs off the line, the
    telemetry-baked racing line and brake marks, and, in the wet, standing water that mirrors the sky.
    About 0.3 to 0.6 ms of GPU time at 1080p `px=1`.
  - custom rendering amounts on top of (or instead of) any tier — `?px=`, `?shadow=`, `?exposure=`,
    `?sun=`, `?hemi=`, `?rim=`, `?bloom=`, `?envmap=` (numbers) and `?ao=`, `?dof=`, `?smaa=` (0/1)
    override that one dial regardless of tier, e.g. `?minlight=1&px=1.75&ao=0`. An explicit `?px=`
    or `?ao=` also pins the live viewer's adaptive quality governor, so it won't silently drift a
    deterministic capture away from the value you asked for.
    `?sun=` and `?hemi=` set the base light levels the weather system then scales (rain dims the
    sun and lifts the hemisphere light), so they work in every tier. Tier defaults, sun / hemi:
    potato 6.4 / 0.5, lowfx and default 6.4 / 0.6, minlight 6.4 / 0.7, medlight 6.4 / 0.75,
    fancylight 9.2 / 0.8, ultra 11 / 0.85, photo 5.2 / 0.3. (Before this fix the weather code reset
    the sun to 6.4 and the hemisphere to 0.6 every frame, so those numbers and the dials had no
    effect; to get the old fancylight or ultra look back, pass `?sun=6.4&hemi=0.6`.)
  - `?hud=` scales the broadcast HUD overlay itself (tower/battle/card/cam/banner) in place, e.g.
    `?hud=1.4` for 140%. Unlike the dials above this isn't a render setting - it's read by
    `watch_overrides/ui/broadcast_watch.js`, not `view3d_watch.js`.
  - `?nooverlay=1` to hide the broadcast HUD for clean captures
  - `?stream=1` render-cost trims meant for real-time capture, not the live viewer

- `scripts/` — Playwright + ffmpeg scripts that drive that server headlessly:
  - `stream_race.py` — live RTMP stream to YouTube (reads `YT_STREAM_KEY` from the environment,
    never hardcode a key). Encodes on the Mac's hardware H.264 encoder (VideoToolbox) so the CPU
    is left to the browser; `STREAM_ENCODER=x264` switches back to software x264. Other knobs:
    `WATCH_URL`, `STREAM_FPS` (default 30), `STREAM_SECONDS` (default 40), `STREAM_BITRATE`
    (kbit/s, default 6500; the hardware encoder holds it as a constant bitrate), `STREAM_SIZE`
    (default 1600x900)
  - `capture_hero_frame.py` — a single 4K still, no HUD, boosted lighting
  - `capture_and_render.py` — capture a fixed window at full quality, encode once to a local MP4
    (no live-pacing constraints, so it can use a slow/high-quality x264 preset)
  - `capture_20hz.py` / `capture_collisions.py` — capture *reproducible state* (camera transform +
    every car's exact position/rotation/color/livery, plus the live track geometry) at 20Hz over a
    window, so a specific moment can be re-rendered later at any quality/resolution — not just a
    flat pixel capture. `capture_collisions.py` additionally flags samples where the renderer's own
    director just logged a car-to-car contact event.
  - `render_from_state.py` — re-render one saved moment from either of the above at full quality.
    Injects the saved track geometry first (`v3.injectTrack`) before placing cars, since the live
    race may have moved to a different circuit since capture — rendering against whatever track is
    *currently* live would otherwise leave the saved car positions floating off the road.
  - `render_test_frame.py` — a synthesized reference frame instead of a captured one: one
    placeholder car at a chosen spot (`CAR_X`/`CAR_Y`/`CAR_Z`/`CAR_ROT`/`CAR_COLOR`, defaulting to a
    point a third of the way around the current track), the sun correctly re-centred on it, and the
    HUD left on (`CAM_DIST`/`CAM_HEIGHT`/`CAM_YAW`/`CAM_FOV` frame the shot; `HUD` passes through to
    `?hud=`). For checking an overlay or lighting change without waiting for a real race moment to
    put a car where you need one.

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

# the photo tier at 1080p, with the settings that streamed cleanest in testing:
YT_STREAM_KEY=xxxx-xxxx-xxxx-xxxx-xxxx STREAM_SIZE=1920x1080 STREAM_BITRATE=12000 \
  WATCH_URL="http://localhost:8732/?stream=1&mode=local&photo=1&px=1.5&ao=0&smaa=1&grain=0&mb=0" \
  python3 scripts/stream_race.py

# or capture reproducible state for later re-rendering:
CAPTURE_SECONDS=30 RUN_DIR=./captures/race1 python3 scripts/capture_20hz.py
python3 scripts/render_from_state.py ./captures/race1/frame_0089.json ./hero.png

# or render a synthesized test frame instead of waiting for a real moment:
CAR_COLOR="#2a6fdb" HUD=1.3 python3 scripts/render_test_frame.py ./test_frame.png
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
