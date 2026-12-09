"""Capture the live race for a fixed duration at full render quality (no streaming shortcuts -
AO, DoF, SMAA, full-res shadows all stay on), then do a single unhurried high-quality encode pass
to an MP4 file. No RTMP, no live-pacing constraints: we just want the best-looking local file.

Two phases:
  1. Capture: CDP screencast (push-based, same approach as the live stream) writes raw RGB frames
     straight to a local .raw file as fast as the browser can render/deliver them. No writer
     thread or fixed cadence needed here - there's no live clock to keep up with.
  2. Render: once we know exactly how many frames arrived over the real capture window, encode
     that raw file to MP4 at the frame rate that actually reproduces real-time playback, using a
     slow x264 preset and a low CRF (quality-targeted, not bitrate-targeted) since there's no
     real-time encoding deadline for a one-off file.
"""
import base64
import io
import os
import subprocess
import sys
import time

import imageio_ffmpeg
from PIL import Image
from playwright.sync_api import sync_playwright

WATCH_URL = os.environ.get("WATCH_URL", "http://localhost:8732/?stream=1")
WIDTH, HEIGHT = 1920, 1080
DURATION_S = int(os.environ.get("CAPTURE_SECONDS", "30"))
RAW_PATH = os.environ.get("RAW_PATH", "./capture.raw")
OUT_PATH = os.environ.get("OUT_PATH", "./pitwall_highlight.mp4")


def capture():
    count = 0
    with open(RAW_PATH, "wb") as raw_f, sync_playwright() as pw:
        browser = pw.chromium.launch(args=[
            "--use-gl=angle", "--use-angle=metal", "--ignore-gpu-blocklist",
            "--enable-gpu-rasterization", "--disable-gpu-sandbox",
        ])
        page = browser.new_page(viewport={"width": WIDTH, "height": HEIGHT})
        print("Loading", WATCH_URL, "(full render quality - no lowfx)")
        page.goto(WATCH_URL, wait_until="load")
        page.wait_for_timeout(3000)

        cdp = page.context.new_cdp_session(page)
        counters = {"n": 0}

        def on_frame(params):
            try:
                data = base64.b64decode(params["data"])
                img = Image.open(io.BytesIO(data)).convert("RGB")
                if img.size != (WIDTH, HEIGHT):
                    img = img.resize((WIDTH, HEIGHT))
                raw_f.write(img.tobytes())
                counters["n"] += 1
                cdp.send("Page.screencastFrameAck", {"sessionId": params["sessionId"]})
            except Exception:
                pass

        cdp.on("Page.screencastFrame", on_frame)
        cdp.send("Page.startScreencast", {
            "format": "jpeg", "quality": 100, "maxWidth": WIDTH, "maxHeight": HEIGHT, "everyNthFrame": 1,
        })
        t0 = time.time()
        page.wait_for_timeout(DURATION_S * 1000)
        actual = time.time() - t0
        try:
            cdp.send("Page.stopScreencast")
        except Exception:
            pass
        browser.close()
        count = counters["n"]
    return count, actual


def render(n_frames, actual_duration):
    fps = n_frames / actual_duration
    ffmpeg = imageio_ffmpeg.get_ffmpeg_exe()
    cmd = [
        ffmpeg, "-y",
        "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{WIDTH}x{HEIGHT}", "-r", f"{fps:.3f}",
        "-i", RAW_PATH,
        "-c:v", "libx264", "-preset", "veryslow", "-crf", "15", "-pix_fmt", "yuv420p",
        OUT_PATH,
    ]
    print(f"Encoding {n_frames} frames at {fps:.2f} fps (preset veryslow, crf 15)...")
    result = subprocess.run(cmd, capture_output=True, text=True)
    print("ffmpeg exit code", result.returncode)
    print("\n".join(result.stderr.strip().splitlines()[-8:]))
    return result.returncode == 0


def main():
    if os.path.exists(RAW_PATH):
        os.remove(RAW_PATH)
    n, actual = capture()
    size_gb = os.path.getsize(RAW_PATH) / 1e9 if os.path.exists(RAW_PATH) else 0
    print(f"Captured {n} frames over {actual:.1f}s ({n/actual:.1f} fps) -> {size_gb:.2f} GB raw")
    if n < 2:
        sys.exit("Not enough frames captured, aborting")
    ok = render(n, actual)
    os.remove(RAW_PATH)
    if ok and os.path.exists(OUT_PATH):
        mb = os.path.getsize(OUT_PATH) / 1e6
        print(f"Done: {OUT_PATH} ({mb:.1f} MB)")
    else:
        sys.exit("Encoding failed")


if __name__ == "__main__":
    main()
