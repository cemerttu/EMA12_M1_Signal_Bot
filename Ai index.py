#!/usr/bin/env python3
"""
EXPERTONOPTION TOKEN CATCHER (no DevTools, no F12 needed)

What it does
- Opens Chrome (or Edge) in a separate small window on ExpertOption.
- You log in there like normal (a free demo account is enough).
- While you log in, this script silently watches the browser's own
  network traffic on your PC and reads the session token the page sends
  to the price socket.
- When it sees the token it writes eo_token.txt next to this file, so
  the AI Index bot picks it up automatically on the next start.

Requirements
    pip install websocket-client requests
(no Playwright, no browser extension, no DevTools panel)

Run
    python eo_token_catcher.py
Then log in inside the window that opens.
Keep that window open (and logged in) while the bot runs - logging out
kills the token.

After it says TOKEN CAPTURED:
    python ai_index_live_three_mode_bot.py --probe
"""

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time

import requests
import websocket

TOKEN_FILE = "eo_token.txt"
DEFAULT_PORT = 9333
DEFAULT_URL = "https://expertoption.com/"
DEFAULT_SECONDS = 900
TOKEN_RE = re.compile(r'"token"\s*:\s*"([^"]{10,})"')


# ------------------------------------------------ browser discovery

def find_browser():
    candidates = []
    if os.name == "nt":
        for root in (os.environ.get("PROGRAMFILES"),
                     os.environ.get("PROGRAMFILES(X86)"),
                     os.environ.get("LOCALAPPDATA")):
            if root:
                candidates.append(os.path.join(
                    root, "Google", "Chrome", "Application", "chrome.exe"))
                candidates.append(os.path.join(
                    root, "Microsoft", "Edge", "Application", "msedge.exe"))
    elif sys.platform == "darwin":
        candidates += [
            "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
            "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
            "/Applications/Chromium.app/Contents/MacOS/Chromium",
        ]
    else:
        for name in ("google-chrome", "google-chrome-stable", "chromium",
                     "chromium-browser", "microsoft-edge"):
            p = shutil.which(name)
            if p:
                candidates.append(p)
    for path in candidates:
        if path and os.path.exists(path):
            return path
    return None


# ------------------------------------------------ CDP helpers

def cdp_list(port):
    try:
        r = requests.get("http://127.0.0.1:%d/json/list" % port, timeout=2)
        return r.json() if r.status_code == 200 else []
    except Exception:
        return []


def attach(ws_url):
    try:
        ws = websocket.create_connection(ws_url, timeout=5, suppress_origin=True)
    except TypeError:  # older websocket-client without suppress_origin
        ws = websocket.create_connection(ws_url, timeout=5)
    ws.settimeout(0.2)
    ws.send(json.dumps({"id": 1, "method": "Network.enable"}))
    return ws


def scan_token(text):
    m = TOKEN_RE.search(text or "")
    if m:
        return m.group(1)
    return None


# ------------------------------------------------ main loop

def main():
    ap = argparse.ArgumentParser(description="Grab the ExpertOption session token without DevTools")
    ap.add_argument("--port", type=int, default=DEFAULT_PORT)
    ap.add_argument("--seconds", type=int, default=DEFAULT_SECONDS,
                    help="how long to keep watching (default 900 = 15 min)")
    ap.add_argument("--browser", default="", help="path to chrome.exe / msedge.exe")
    ap.add_argument("--url", default=DEFAULT_URL)
    ap.add_argument("--headless", action="store_true", help="only for testing")
    ap.add_argument("--save", default="", help="where to write the token file")
    args = ap.parse_args()

    exe = args.browser or find_browser()
    if not exe:
        print("Could not find Chrome or Edge.")
        print("Run again with:  python eo_token_catcher.py --browser \"C:\\path\\to\\chrome.exe\"")
        return 2

    profile = os.path.join(tempfile.gettempdir(), "eo_token_profile_%d" % args.port)
    cmd = [
        exe,
        "--remote-debugging-port=%d" % args.port,
        "--user-data-dir=%s" % profile,
        "--no-first-run",
        "--no-default-browser-check",
        "--window-size=1200,860",
    ]
    if args.headless:
        cmd.append("--headless=new")
    if os.name == "posix" and hasattr(os, "geteuid") and os.geteuid() == 0:
        cmd.append("--no-sandbox")
    cmd.append(args.url)

    print("Browser:", os.path.basename(exe))
    print("Starting a browser window...")
    proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    # wait for the debugging port to answer
    for _ in range(60):
        if cdp_list(args.port):
            break
        if proc.poll() is not None:
            print("Browser closed immediately. Try another browser with --browser.")
            return 2
        time.sleep(0.5)
    else:
        print("The browser did not open its debugging port. Is it already running with the same profile?")
        return 2

    print()
    print("=" * 62)
    print(" A browser window is now open on ExpertOption.")
    print(" Log in there (demo account is fine) and open the trading screen.")
    print(" Waiting for the price socket message with the token...")
    print("=" * 62)
    print(" (Keep this window open while the bot runs. Ctrl+C here to cancel.)")
    print()

    attached = {}
    deadline = time.time() + args.seconds
    next_list = 0.0
    token = None
    start = time.time()

    try:
        while time.time() < deadline and not token:
            if time.time() >= next_list:
                next_list = time.time() + 2.0
                for t in cdp_list(args.port):
                    if t.get("type") != "page":
                        continue
                    tid = t.get("id")
                    ws_url = t.get("webSocketDebuggerUrl")
                    if not tid or not ws_url or tid in attached:
                        continue
                    try:
                        attached[tid] = attach(ws_url)
                        if not args.headless:
                            pass  # quietly attached
                    except Exception:
                        continue

            for tid in list(attached.keys()):
                ws = attached[tid]
                try:
                    raw = ws.recv()
                except websocket.WebSocketTimeoutException:
                    continue
                except Exception:
                    try:
                        ws.close()
                    except Exception:
                        pass
                    attached.pop(tid, None)
                    continue
                if not raw:
                    continue
                try:
                    msg = json.loads(raw)
                except Exception:
                    continue
                if msg.get("method") not in ("Network.webSocketFrameSent",
                                              "Network.webSocketFrameReceived"):
                    continue
                payload = (msg.get("params") or {}).get("response") or {}
                text = payload.get("payloadData") or ""
                token = scan_token(text)
                if token:
                    break

            if not token and int(time.time() - start) % 30 == 0:
                pass

    except KeyboardInterrupt:
        print("\nCancelled.")
        return 130

    if not token:
        print("No token appeared in %d seconds." % args.seconds)
        print("Make sure you actually reached the trading screen (charts visible), then run again.")
        return 1

    path = args.save or os.path.join(os.path.dirname(os.path.abspath(__file__)), TOKEN_FILE)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(token)
    print()
    print("TOKEN CAPTURED. Saved to:", path)
    print("Token looks like: %s...%s  (%d characters)" % (token[:6], token[-4:], len(token)))
    print()
    print("Now run:   python ai_index_live_three_mode_bot.py --probe")
    print("Keep the browser window OPEN and logged in - logging out kills the token.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
