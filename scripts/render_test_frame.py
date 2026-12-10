"""One-off: render a reference frame with a single placeholder car at a chosen spot on the track,
the sun correctly re-centred on it, and the broadcast HUD left on (unlike the hero-shot scripts,
which pass ?nooverlay=1) - for checking an overlay or lighting change without waiting for a real
race to put a car where you need one.

Uses local mode (the in-process two-bot race, see watch_server.py) so the HUD has real tower/
battle/card content to show, and calls window.v3.injectTestFrame() (added to the view3d_watch.js
fork) to freeze the scene and place the placeholder car - same injectState() machinery
render_from_state.py uses, just with a synthesized state instead of a captured one.

Usage:
  python3 scripts/render_test_frame.py [out_path]
  CAR_X=12 CAR_Z=-4 CAR_ROT=15 HUD=1.3 python3 scripts/render_test_frame.py
"""
import json
import math
import os
import sys
import urllib.request

from playwright.sync_api import sync_playwright

# ?hud= scales the broadcast overlay panels (watch_server.py's fx dial parsing); ?fancylight= is
# the same boosted-lighting tier the other hero-shot scripts use. No ?nooverlay= - the whole point
# here is to see the HUD at this car/lighting/size combination, not a clean plate.
HUD = os.environ.get("HUD", "")
WATCH_URL = f"http://localhost:8732/?mode=local&fancylight=1" + (f"&hud={HUD}" if HUD else "")
WIDTH, HEIGHT = 1920, 1080
OUT_PATH = sys.argv[1] if len(sys.argv) > 1 else os.environ.get("OUT_PATH", "./pitwall_test_frame.png")


def default_car_spot():
    """A point a third of the way around the current track, safely clear of the pit lane - the
    pit lane straddles s=0 (it exits just past the start/finish line and re-enters just before
    it, per /api/track's "pit" field), so (world x/z = 0, 0) itself usually lands inside the pit
    lane's own fencing/garages rather than on open tarmac."""
    try:
        with urllib.request.urlopen("http://localhost:8732/api/track", timeout=5) as r:
            t = json.load(r)
        i = len(t["centerline"]) // 3
        x, y = t["centerline"][i]
        return x, -y, math.degrees(t["heading"][i])   # world z = -sim y, per view3d_watch.js's P()
    except Exception as e:
        print("couldn't fetch a default on-track spot, falling back to the origin:", e)
        return 0.0, 0.0, 0.0


_DX, _DZ, _DROT = default_car_spot()
CAR = {
    "x": float(os.environ.get("CAR_X", _DX)),
    "y": float(os.environ.get("CAR_Y", "0")),
    "z": float(os.environ.get("CAR_Z", _DZ)),
    "rotY": float(os.environ.get("CAR_ROT", _DROT)),
    "color": os.environ.get("CAR_COLOR", "#c9ced6"),
}
CAM = {
    "dist": float(os.environ.get("CAM_DIST", "8")),
    "height": float(os.environ.get("CAM_HEIGHT", "2")),
    # relative to the car's own heading (0 = dead behind) - injectTestFrame() adds car.rotY itself,
    # so this stays a sensible "just off dead-behind" shot regardless of which way the car points.
    "yaw": float(os.environ.get("CAM_YAW", "25")),
    "fov": float(os.environ.get("CAM_FOV", "32")),
}

with sync_playwright() as pw:
    browser = pw.chromium.launch(args=[
        "--use-gl=angle", "--use-angle=metal", "--ignore-gpu-blocklist",
        "--enable-gpu-rasterization", "--disable-gpu-sandbox",
    ])
    page = browser.new_page(viewport={"width": WIDTH, "height": HEIGHT})
    print("Loading", WATCH_URL, f"at {WIDTH}x{HEIGHT}")
    page.goto(WATCH_URL, wait_until="load")
    page.wait_for_function(
        "window.v3 && window.v3.gfx && window.v3.isCarModelReady && window.v3.isCarModelReady()",
        timeout=30000,
    )
    page.wait_for_timeout(1500)   # let the HUD paint at least once (tower/card need a snapshot)

    result = page.evaluate("(a) => window.v3.injectTestFrame(a)", {"car": CAR, "cam": CAM})
    if not result["carProtoReady"]:
        print("WARNING: car model was not ready yet - the placeholder may render as a box")
    if result["errors"]:
        print("per-car errors:", result["errors"])

    page.wait_for_timeout(400)   # let the newly-built car mesh/texture finish uploading
    page.screenshot(path=OUT_PATH, type="png")
    browser.close()

print("saved", OUT_PATH, f"{os.path.getsize(OUT_PATH)/1e6:.1f} MB")
print(f"car at ({CAR['x']}, {CAR['y']}, {CAR['z']}), facing {CAR['rotY']}°")
