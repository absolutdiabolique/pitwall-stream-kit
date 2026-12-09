"""Capture 30 seconds of the live race at 20 Hz (every 50ms): a rough minlight preview JPEG plus
the full reproducible state (camera transform + every car's exact position/rotation/color/livery)
for each sample. Saved persistently under captures/ (not /tmp), one subfolder per run.
"""
import base64
import json
import os
import time

from playwright.sync_api import sync_playwright

WATCH_URL = "http://localhost:8732/?stream=1&nooverlay=1&minlight=1"
PREVIEW_W, PREVIEW_H = 960, 540
DURATION_S = int(os.environ.get("CAPTURE_SECONDS", "30"))
HZ = float(os.environ.get("CAPTURE_HZ", "20"))
SAMPLE_EVERY = 1.0 / HZ

RUN_DIR = os.environ.get("RUN_DIR", f"./captures/race_20hz_{int(time.time())}")

EXTRACT_JS = """() => {
  const v3 = window.v3;
  if (!v3 || !v3.gfx) return null;
  const cam = v3.gfx.camera;
  const cars = [];
  for (const [id, m] of v3.cars) {
    cars.push({ id, x: m.g.position.x, y: m.g.position.y, z: m.g.position.z,
                rotY: m.g.rotation.y, color: m.color, liv: m.liv || null });
  }
  return {
    cam: { pos: [cam.position.x, cam.position.y, cam.position.z],
           quat: [cam.quaternion.x, cam.quaternion.y, cam.quaternion.z, cam.quaternion.w],
           fov: cam.fov },
    cars,
  };
}"""


def main():
    os.makedirs(RUN_DIR, exist_ok=True)
    print("Saving to", RUN_DIR)

    with sync_playwright() as pw:
        browser = pw.chromium.launch(args=[
            "--use-gl=angle", "--use-angle=metal", "--ignore-gpu-blocklist",
            "--enable-gpu-rasterization", "--disable-gpu-sandbox",
        ])
        page = browser.new_page(viewport={"width": PREVIEW_W, "height": PREVIEW_H})
        print("Loading", WATCH_URL)
        page.goto(WATCH_URL, wait_until="load")
        page.wait_for_timeout(3000)

        # the race can move to a different circuit between capture and a later re-render, which
        # otherwise leaves saved car positions floating over the wrong road - save the exact track
        # geometry that's live right now, once, alongside the per-frame car/camera state.
        track = page.evaluate("window.v3 && window.v3.getTrack && window.v3.getTrack()")
        with open(f"{RUN_DIR}/track.json", "w") as f:
            json.dump(track, f)
        print("Saved track geometry:", "ok" if track else "MISSING (v3.getTrack unavailable)")

        cdp = page.context.new_cdp_session(page)
        latest = {"jpg": None}

        def on_frame(params):
            try:
                latest["jpg"] = base64.b64decode(params["data"])
                cdp.send("Page.screencastFrameAck", {"sessionId": params["sessionId"]})
            except Exception:
                pass

        cdp.on("Page.screencastFrame", on_frame)
        cdp.send("Page.startScreencast", {
            "format": "jpeg", "quality": 70, "maxWidth": PREVIEW_W, "maxHeight": PREVIEW_H, "everyNthFrame": 1,
        })

        t0 = time.time()
        idx = 0
        next_sample = 0.0
        missed = 0
        while time.time() - t0 < DURATION_S:
            elapsed = time.time() - t0
            if elapsed >= next_sample:
                if latest["jpg"] is not None:
                    jpg = latest["jpg"]
                    state = page.evaluate(EXTRACT_JS)
                    with open(f"{RUN_DIR}/frame_{idx:04d}.jpg", "wb") as f:
                        f.write(jpg)
                    with open(f"{RUN_DIR}/frame_{idx:04d}.json", "w") as f:
                        json.dump({"elapsed": round(elapsed, 3), **(state or {})}, f)
                    idx += 1
                else:
                    missed += 1
                next_sample += SAMPLE_EVERY
            page.wait_for_timeout(5)

        try:
            cdp.send("Page.stopScreencast")
        except Exception:
            pass
        browser.close()

    manifest = {"run_dir": RUN_DIR, "duration_s": DURATION_S, "target_hz": HZ,
                "samples_saved": idx, "samples_missed": missed}
    with open(f"{RUN_DIR}/manifest.json", "w") as f:
        json.dump(manifest, f, indent=2)
    print(f"Captured {idx} samples ({idx/DURATION_S:.1f} actual Hz), {missed} missed, "
          f"into {RUN_DIR}")


if __name__ == "__main__":
    main()
