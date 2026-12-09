"""Re-render a saved state (exact camera transform + every car's exact position/rotation/color)
at full hero quality.

Calls v3.injectState() (added to the view3d_watch.js fork) rather than poking v3.cars directly -
the live feed's car ids can't be trusted to still mean the same thing by the time we render (a
new race session reassigns them from scratch), so injectState builds any car mesh that's missing
instead of silently skipping it, and isolates errors per-car so one bad mesh can't abort the rest.
"""
import json
import os
import sys

from playwright.sync_api import sync_playwright

WATCH_URL = "http://localhost:8732/?stream=1&nooverlay=1&fancylight=1"
WIDTH, HEIGHT = 3840, 2160


def render(state_path, out_path):
    with open(state_path) as f:
        state = json.load(f)

    track_path = os.path.join(os.path.dirname(state_path), "track.json")
    track = None
    if os.path.exists(track_path):
        with open(track_path) as f:
            track = json.load(f)

    with sync_playwright() as pw:
        browser = pw.chromium.launch(args=[
            "--use-gl=angle", "--use-angle=metal", "--ignore-gpu-blocklist",
            "--enable-gpu-rasterization", "--disable-gpu-sandbox",
        ])
        page = browser.new_page(viewport={"width": WIDTH, "height": HEIGHT})
        page.goto(WATCH_URL, wait_until="load")
        # the car model (Draco-compressed GLTF) loads async and a fresh browser launch has no
        # cache from any previous run - a fixed sleep was flaky, so poll for it explicitly instead.
        page.wait_for_function(
            "window.v3 && window.v3.gfx && window.v3.isCarModelReady && window.v3.isCarModelReady()",
            timeout=20000,
        )
        page.wait_for_timeout(100)   # let any already-scheduled frame finish before we freeze+override

        if track is not None:
            # the live race may have moved to a different circuit since capture - force back the
            # exact track that was live when these car positions were recorded, not whatever's
            # live now, or the cars end up floating over the wrong road.
            track_result = page.evaluate("(track) => window.v3.injectTrack(track)", track)
            if not track_result["builtOk"]:
                print("WARNING: track rebuild failed:", track_result.get("error"))
        else:
            print("WARNING: no track.json next to this state - rendering against whatever track "
                  "is live now, which may not match the saved car positions")

        result = page.evaluate("(state) => window.v3.injectState(state)", state)
        if not result["carProtoReady"]:
            print("WARNING: car model (carProto) was not ready yet - cars may render as placeholder boxes")
        if result["errors"]:
            print("per-car errors (these cars were skipped, not aborted the whole batch):", result["errors"])
        for row in result["debug"]:
            print("  ", row)
        page.wait_for_timeout(400)   # let any newly-built car mesh/texture finish uploading
        final_vis = page.evaluate("""(ids) => ids.map(id => {
            const m = window.v3.cars.get(id);
            return m ? { id, hiVisible: m.hi && m.hi.visible, loVisible: m.lo && m.lo.visible, bodyChildren: m.hi ? m.hi.children.length : -1 } : { id, missing: true };
        })""", [c["id"] for c in state["cars"]])
        print("final visibility right before screenshot:")
        for row in final_vis:
            print("  ", row)
        page.evaluate("window.v3.gfx.composer.render()")
        page.screenshot(path=out_path, type="png")
        browser.close()
    print(f"{state_path} (t={state['elapsed']}s) -> {out_path}: "
          f"{len(state['cars'])} cars in state, {os.path.getsize(out_path)/1e6:.1f} MB")


if __name__ == "__main__":
    state_path, out_path = sys.argv[1], sys.argv[2]
    render(state_path, out_path)
