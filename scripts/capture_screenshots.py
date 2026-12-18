#!/usr/bin/env python3
"""Capture dashboard screenshots into docs/screenshots/ from the running app.

Prereqs:  pip install playwright && playwright install chromium
Start the app first (see README), then:
    python3 scripts/capture_screenshots.py [--url http://localhost:5173]
"""
import argparse
import os

from playwright.sync_api import sync_playwright

PAGES = ["dashboard", "allocations", "agent", "analytics", "outputs"]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default="http://localhost:5173")
    a = ap.parse_args()
    out = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "docs", "screenshots")
    os.makedirs(out, exist_ok=True)
    with sync_playwright() as p:
        b = p.chromium.launch()
        for label, vp in (("desktop", {"width": 1440, "height": 900}), ("mobile", {"width": 390, "height": 844})):
            pg = b.new_page(viewport=vp)
            for name in PAGES:
                pg.goto(f"{a.url}/#{name}")
                pg.wait_for_load_state("networkidle")
                pg.wait_for_timeout(600)  # let charts finish animating
                path = os.path.join(out, f"{name}-{label}.png")
                pg.screenshot(path=path, full_page=True)
                print("saved", path)
        b.close()


if __name__ == "__main__":
    main()
