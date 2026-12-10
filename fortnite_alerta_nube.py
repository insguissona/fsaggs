"""
Fortnite Island Alerts - desktop app (Windows).
Live panel of all islands of a creator + popup/sound alert when one goes above a threshold.
Optional: also sends the alert to your phone (ntfy) and Discord (see config.json).
"""
import json
import os
import queue
import sys
import threading
import time
import tkinter as tk
import webbrowser
from datetime import datetime, timedelta, timezone
from tkinter import ttk

import requests

try:
    import winsound
except ImportError:          # not on Windows
    winsound = None

BASE = "https://api.fortnite.com"
API = BASE + "/ecosystem/v1/islands"
APP_DIR = os.path.dirname(sys.executable if getattr(sys, "frozen", False) else os.path.abspath(__file__))
CONFIG_FILE = os.path.join(APP_DIR, "config.json")
ISLANDS_FILE = os.path.join(APP_DIR, "mis_islas.json")   # same file the cloud script uses
DEFAULTS = {
    "creator": "marcusz",
    "threshold": 15,
    "interval_seconds": 120,
    "window_minutes": 45,
    "ntfy_topic": "",          # optional: also alert your phone
    "discord_webhook": "",     # optional: also alert Discord
}


def load_config():
    cfg = dict(DEFAULTS)
    if os.path.exists(CONFIG_FILE):
        try:
            cfg.update(json.load(open(CONFIG_FILE, encoding="utf-8")))
        except Exception:
            pass
    else:
        json.dump(cfg, open(CONFIG_FILE, "w", encoding="utf-8"), indent=2)
    return cfg


def get_json(url, **kw):
    for attempt in range(4):
        r = requests.get(url, timeout=20, **kw)
        if r.status_code == 429:
            time.sleep(5 * (attempt + 1))
            continue
        r.raise_for_status()
        return r.json()
    raise RuntimeError("Rate limited by the API")


class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.cfg = load_config()
        self.title("Fortnite Island Alerts")
        self.geometry("620x460")
        self.q = queue.Queue()
        self.stop = threading.Event()
        self.wake = threading.Event()
        self.islands = {}
        self.alerted = {}
        self.players = {}

        top = ttk.Frame(self, padding=8)
        top.pack(fill="x")
        ttk.Label(top, text="Alert above:").pack(side="left")
        self.threshold = tk.IntVar(value=int(self.cfg["threshold"]))
        ttk.Spinbox(top, from_=1, to=10000, width=6, textvariable=self.threshold).pack(side="left", padx=4)
        ttk.Label(top, text="players").pack(side="left")
        ttk.Button(top, text="Test alert", command=lambda: self.show_alert("Test island", 99, None)).pack(side="right")
        ttk.Button(top, text="Check now", command=self.wake.set).pack(side="right", padx=6)

        cols = ("island", "players", "status")
        self.tree = ttk.Treeview(self, columns=cols, show="headings")
        for c, w in (("island", 330), ("players", 90), ("status", 170)):
            self.tree.heading(c, text=c.capitalize())
            self.tree.column(c, width=w, anchor="w" if c == "island" else "center")
        self.tree.pack(fill="both", expand=True, padx=8)
        self.tree.tag_configure("hot", background="#ffd9a8")
        self.tree.bind("<Double-1>", self.open_selected)

        self.status = tk.StringVar(value="Starting...")
        ttk.Label(self, textvariable=self.status, padding=8).pack(fill="x")
        ttk.Label(self, text="Double-click an island to open it on fortnite.gg",
                  foreground="gray", padding=(8, 0, 8, 8)).pack(fill="x")

        self.protocol("WM_DELETE_WINDOW", self.on_close)
        threading.Thread(target=self.worker, daemon=True).start()
        self.after(300, self.poll)

    # ---------- background worker ----------
    def worker(self):
        try:
            self.islands = self.load_islands()
        except Exception as e:
            self.q.put(("status", f"Error finding islands: {e}"))
            return
        if not self.islands:
            self.q.put(("status", "No islands found for this creator. Check config.json"))
            return
        for code, title in self.islands.items():
            self.q.put(("row", code, title, None))
        while not self.stop.is_set():
            for code, title in self.islands.items():
                if self.stop.is_set():
                    return
                try:
                    peak = self.peak(code)
                except Exception as e:
                    self.q.put(("status", f"Error: {e}"))
                    continue
                self.q.put(("row", code, title, peak))
                thr = self.current_threshold()
                if peak is None:
                    self.alerted[code] = False
                elif peak > thr and not self.alerted.get(code):
                    self.alerted[code] = True
                    self.q.put(("alert", code, title, peak))
                    self.notify_phone(code, title, peak)
                elif peak <= thr:
                    self.alerted[code] = False
                time.sleep(0.3)
            self.q.put(("sort",))
            self.q.put(("status", f"Last check: {datetime.now():%H:%M:%S}  |  {len(self.islands)} islands"))
            self.wake.wait(timeout=int(self.cfg["interval_seconds"]))
            self.wake.clear()

    def current_threshold(self):
        try:
            return int(self.threshold.get())
        except Exception:
            return int(self.cfg["threshold"])

    def load_islands(self):
        islands = {}
        if os.path.exists(ISLANDS_FILE):
            islands = json.load(open(ISLANDS_FILE, encoding="utf-8"))
        if islands:
            return islands
        creator = self.cfg["creator"].lower()
        url, params, page = API, None, 0
        while url and page < 3000 and not self.stop.is_set():
            data = get_json(url, params=params)
            for isl in data.get("data", []):
                if str(isl.get("creatorCode", "")).lower() == creator:
                    islands[isl["code"]] = isl.get("title", isl["code"])
            page += 1
            if page % 25 == 0:
                self.q.put(("status", f"First scan: {page} pages, {len(islands)} islands found (takes a few minutes)..."))
            nxt = (data.get("links") or {}).get("next")
            url = (BASE + nxt) if nxt and nxt.startswith("/") else nxt
            params = None
            time.sleep(0.2)
        json.dump(islands, open(ISLANDS_FILE, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
        return islands

    def peak(self, code):
        now = datetime.now(timezone.utc)
        start = now - timedelta(minutes=int(self.cfg["window_minutes"]))
        data = get_json(f"{API}/{code}/metrics/minute/peak-ccu",
                        params={"from": start.isoformat(), "to": now.isoformat()})
        values = [p["value"] for p in data.get("intervals", []) if p.get("value") is not None]
        return max(values) if values else None

    def notify_phone(self, code, title, peak):
        link = f"https://fortnite.gg/island?code={code}"
        try:
            if self.cfg.get("ntfy_topic"):
                requests.post(f"https://ntfy.sh/{self.cfg['ntfy_topic']}",
                              data=f"{peak} players right now".encode("utf-8"),
                              headers={"Title": f"🔥 {title}".encode("utf-8"), "Click": link,
                                       "Priority": "high", "Tags": "fire"}, timeout=15)
            if self.cfg.get("discord_webhook"):
                requests.post(self.cfg["discord_webhook"],
                              json={"content": f"🔥 **{title}** has **{peak}** players! {link}"}, timeout=15)
        except requests.RequestException:
            pass

    # ---------- UI side ----------
    def poll(self):
        try:
            while True:
                msg = self.q.get_nowait()
                kind = msg[0]
                if kind == "row":
                    self.update_row(*msg[1:])
                elif kind == "sort":
                    self.sort_rows()
                elif kind == "status":
                    self.status.set(msg[1])
                elif kind == "alert":
                    self.show_alert(msg[2], msg[3], msg[1])
        except queue.Empty:
            pass
        if not self.stop.is_set():
            self.after(400, self.poll)

    def update_row(self, code, title, peak):
        self.players[code] = peak
        thr = self.current_threshold()
        if peak is None:
            vals, tags = (title, "-", "No data (<5 players)"), ()
        elif peak > thr:
            vals, tags = (title, peak, "Above threshold!"), ("hot",)
        else:
            vals, tags = (title, peak, "OK"), ()
        if self.tree.exists(code):
            self.tree.item(code, values=vals, tags=tags)
        else:
            self.tree.insert("", "end", iid=code, values=vals, tags=tags)

    def sort_rows(self):
        order = sorted(self.players, key=lambda c: (self.players[c] is None, -(self.players[c] or 0)))
        for i, code in enumerate(order):
            self.tree.move(code, "", i)

    def show_alert(self, title, peak, code):
        if winsound:
            try:
                winsound.MessageBeep(winsound.MB_ICONEXCLAMATION)
            except Exception:
                pass
        win = tk.Toplevel(self)
        win.title("Players alert")
        win.attributes("-topmost", True)
        win.geometry("340x160")
        ttk.Label(win, text=f"🔥 {title}", font=("Segoe UI", 13, "bold"), wraplength=310).pack(pady=(16, 4))
        ttk.Label(win, text=f"{peak} players right now", font=("Segoe UI", 11)).pack()
        row = ttk.Frame(win)
        row.pack(pady=16)
        if code:
            ttk.Button(row, text="Open island",
                       command=lambda: webbrowser.open(f"https://fortnite.gg/island?code={code}")).pack(side="left", padx=6)
        ttk.Button(row, text="Close", command=win.destroy).pack(side="left", padx=6)

    def open_selected(self, _event):
        sel = self.tree.selection()
        if sel:
            webbrowser.open(f"https://fortnite.gg/island?code={sel[0]}")

    def on_close(self):
        self.stop.set()
        self.wake.set()
        self.destroy()


if __name__ == "__main__":
    App().mainloop()
