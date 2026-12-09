"""One-off: capture a single still frame of the live race at 4K, full render quality, boosted
("fancy") lighting, and no HUD overlay at all - a hero shot, not a broadcast frame."""
import os
import time

from playwright.sync_api import sync_playwright

WATCH_URL = "http://localhost:8732/?stream=1&nooverlay=1&fancylight=1"
WIDTH, HEIGHT = 3840, 2160
OUT_PATH = os.environ.get("OUT_PATH", "./pitwall_hero_4k.png")

with sync_playwright() as pw:
    browser = pw.chromium.launch(args=[
        "--use-gl=angle", "--use-angle=metal", "--ignore-gpu-blocklist",
        "--enable-gpu-rasterization", "--disable-gpu-sandbox",
    ])
    page = browser.new_page(viewport={"width": WIDTH, "height": HEIGHT})
    print("Loading", WATCH_URL, f"at {WIDTH}x{HEIGHT}")
    page.goto(WATCH_URL, wait_until="load")
    page.wait_for_timeout(4000)   # let the track/shadows/env map finish building
    page.screenshot(path=OUT_PATH, type="png")
    browser.close()

print("saved", OUT_PATH, f"{os.path.getsize(OUT_PATH)/1e6:.1f} MB")
