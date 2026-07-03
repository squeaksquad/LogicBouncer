"""Automated smoke test: drives BouncerUI end-to-end without Logic Pro."""
import sys

sys.path.insert(0, str(__import__("pathlib").Path(__file__).resolve().parent.parent))
from bouncer.ui import BouncerUI

FAILURES = []


def loader(post_status):
    names = [
        ("Kick", "track"), ("Snare", "track"), ("DRUMS", "folder"),
        ("Adlib 1", "track"), ("Adlib 1", "track"), ("Reverb Bus", "aux"),
    ]
    return [
        {"number": i, "name": n, "kind": k, "position": i - 1, "layout_item": None}
        for i, (n, k) in enumerate(names, 1)
    ], None


def check(label, cond):
    print(("PASS " if cond else "FAIL ") + label)
    if not cond:
        FAILURES.append(label)


orig_init = BouncerUI.__init__


def patched_init(self, loader_fn, bounce_fn=None):
    self._loader_fn = loader_fn
    self._bounce_fn = bounce_fn

    def run_checks():
        try:
            check("tracks loaded", len(self.rows) == 6)
            check("palette: dark bg", str(self.c_bg).startswith("#1"))
            check("palette: accent set", str(self.c_accent).startswith("#"))
            check("start btn is RoundButton",
                  type(self._start_btn).__name__ == "RoundButton")
            self._start_btn.config(state="normal", text="Start Bouncing")
            check("roundbutton config works", self._start_btn._state == "normal")
            check("dedup default ON", self.deduplicate_names.get() is True)
            check("header shows counts", "of 6" in self._tracks_header.cget("text"))

            # hover paint / unpaint
            check("rows are rounded cards",
                  type(self.rows[0]["frame"]).__name__ == "CardRow")
            self._set_hover(self.rows[1])
            check("hover paints row",
                  self.rows[1]["frame"].content.cget("bg") == str(self.c_hover))
            self._set_hover(None)
            check("hover clears",
                  self.rows[1]["frame"].content.cget("bg") == str(self.c_panel))

            # actual rendered colors
            fills = {self._start_btn.itemcget(i, "fill")
                     for i in self._start_btn.find_all()}
            check("start button accent fill", self.c_accent in fills)
            check("scrollbar is SlimScrollbar",
                  type(self._track_sb).__name__ == "SlimScrollbar")
            self._track_sb.set(0.0, 0.4)
            check("slim scrollbar draws thumb",
                  len(self._track_sb.find_all()) == 1)

            # click outside an active edit cancels it
            import types
            r_esc = self.rows[2]
            orig_name = r_esc["track"]["name"]
            self._start_name_edit(r_esc)
            r_esc["name_entry"].delete(0, "end")
            r_esc["name_entry"].insert(0, "SHOULD NOT COMMIT")
            self._click_outside_edit(types.SimpleNamespace(widget=self.root))
            check("click outside cancels edit",
                  not r_esc["editing"] and r_esc["custom_name"] == ""
                  and r_esc["name_label"].cget("text") == orig_name)

            # double-click ordering: Button-1 fires alongside Double-Button-1
            # on the same press, but a click on the row's own edit-trigger
            # widgets must not cancel the edit it just started
            r_dbl = self.rows[3]
            self._start_name_edit(r_dbl)
            self._click_outside_edit(types.SimpleNamespace(widget=r_dbl["name_label"]))
            check("double-click on own label doesn't cancel edit",
                  r_dbl["editing"])
            self._click_outside_edit(types.SimpleNamespace(widget=self.root))
            check("click outside still cancels after double-click fix",
                  not r_dbl["editing"])

            # Esc no longer quits the app
            check("no global Esc binding", not self.root.bind("<Escape>"))

            # inline rename
            r = self.rows[0]
            self._start_name_edit(r)
            r["name_entry"].delete(0, "end")
            r["name_entry"].insert(0, "Kick RENAMED")
            self._commit_name_edit(r)
            check("rename commits", r["custom_name"] == "Kick RENAMED")
            check("rename label updated", r["name_label"].cget("text") == "Kick RENAMED")

            # drag swap
            first = self.rows[0]["track"]["name"]
            self._swap(0, 1)
            check("swap reorders", self.rows[1]["track"]["name"] == first)

            # preview reflects first selected row
            self.vars["prefix"].set("MIX")
            self._update_preview()
            check("preview built", self.preview.cget("text").endswith(".wav"))
            check("preview has prefix", "MIX" in self.preview.cget("text"))

            # confirm produces cfg (no bounce_fn -> stores result);
            # bounce settings plumbing rides along
            self._bounce_settings = {"sample_rate": "48 kHz", "mode": "Offline"}
            self._confirm()
            check("confirm built cfg", self.result is not None
                  and self.result["deduplicate_names"] is True
                  and len(self.result["tracks"]) >= 1)
            check("bounce settings in cfg",
                  self.result["bounce_settings"] ==
                  {"sample_rate": "48 kHz", "mode": "Offline"})
        except Exception as e:
            FAILURES.append(f"exception: {e!r}")
            print("FAIL exception:", repr(e))
        finally:
            try:
                self.root.destroy()
            except Exception:
                pass

    import threading
    self._app = None
    self.all_tracks = []
    self.stop_event = threading.Event()
    self.result = None
    self._drag_row = None
    self._drag_y = 0
    self.rows = []

    import tkinter as tk
    self.root = tk.Tk()
    self.root.title("Logic Bouncer")
    self._init_style()
    self._build_ui()
    self._start_loading()
    self.root.after(1500, run_checks)
    self.root.mainloop()


BouncerUI.__init__ = patched_init
BouncerUI(loader_fn=loader, bounce_fn=None)

print("=" * 40)
if FAILURES:
    print(f"{len(FAILURES)} FAILURE(S)")
    sys.exit(1)
print("ALL CHECKS PASSED")
