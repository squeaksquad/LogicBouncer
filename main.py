#!/usr/bin/env python3
"""
Logic Bouncer
-------------
Batch solo+bounce Logic Pro tracks with custom naming.

Usage:
    python3 main.py

Requirements:
    - Logic Pro must be running with a project open
    - Terminal (or app) must have Accessibility access:
      System Settings > Privacy & Security > Accessibility
    - pip install pyobjc-framework-ApplicationServices
    - brew install python-tk@3.12
"""

import sys
import time
import traceback
import tkinter as tk
from tkinter import messagebox

from bouncer.ax import ax_get
from bouncer.logic import (
    connect, activate, get_tracks,
    focus_arrange_window, home_to_top, solo_track, clear_solo,
)
from bouncer.bounce import (
    build_filename, trigger_bounce,
    confirm_bounce_options, enter_filename_and_bounce,
    wait_for_bounce_complete,
)
from bouncer.ui import BouncerUI


# ---------------------------------------------------------------------------
# Startup helpers
# ---------------------------------------------------------------------------

def _check_ax_permission() -> bool:
    """Return True if this process has Accessibility access."""
    try:
        from ApplicationServices import AXIsProcessTrustedWithOptions
        return bool(AXIsProcessTrustedWithOptions(None, False))
    except Exception:
        return True  # can't verify — proceed and let it fail naturally


def _min_wait(start: float, min_s: float = 0.5) -> None:
    """Sleep until at least min_s seconds have elapsed since start."""
    elapsed = time.monotonic() - start
    if elapsed < min_s:
        time.sleep(min_s - elapsed)


# ---------------------------------------------------------------------------
# Loader — runs on a background thread inside BouncerUI
# ---------------------------------------------------------------------------

def _loader(post_status) -> tuple:
    """
    Called by BouncerUI on a background thread. Calls post_status(text) to
    update the in-window status label, then returns (tracks, app) on success
    or raises RuntimeError with a user-readable message on failure.

    activate() is called here, after get_tracks(), to satisfy the constraint
    that AX element references must be captured before Logic comes to the
    foreground.
    """
    # ── Step 1: Accessibility permissions ────────────────────────────────────
    post_status("Checking Accessibility permissions…")
    t = time.monotonic()
    ax_ok = _check_ax_permission()
    _min_wait(t)

    if not ax_ok:
        raise RuntimeError(
            "Accessibility permission required.\n\n"
            "Open System Settings > Privacy & Security > Accessibility,\n"
            "enable access for Terminal (or this app), then relaunch."
        )

    # ── Step 2: Connect to Logic Pro ─────────────────────────────────────────
    post_status("Connecting to Logic Pro…")
    t = time.monotonic()
    try:
        pid, app = connect()
    except RuntimeError as e:
        _min_wait(t)
        raise RuntimeError(
            "Logic Pro must be running with a project open.\n\n"
            f"Detail: {e}"
        )

    # Verify the AX window tree is readable.  An empty result means Logic is
    # running but no project is open, or Accessibility just became active and
    # hasn't taken effect for this process yet.
    windows = ax_get(app, "AXWindows")
    _min_wait(t)

    if not windows:
        raise RuntimeError(
            "Logic Pro must be running with a project open.\n\n"
            "Make sure a project is loaded, then relaunch."
        )

    # ── Step 3: Read tracks ───────────────────────────────────────────────────
    post_status("Reading tracks…")
    t = time.monotonic()
    tracks = get_tracks(app)
    _min_wait(t)

    if not tracks:
        raise RuntimeError(
            "No tracks found.\n\n"
            "Make sure Logic's arrange window is open and visible, then relaunch."
        )

    # Bring Logic forward now that AX elements are safely captured.
    # activate() must come after get_tracks() or element refs go stale.
    activate()

    print(f"Connected to Logic Pro (PID {pid}), {len(tracks)} track(s) found.")
    return tracks, app


# ---------------------------------------------------------------------------
# Bounce loop — runs on a background thread (started by BouncerUI)
# ---------------------------------------------------------------------------

def run_bounce(cfg, stop_event):
    """
    Drives the solo→bounce→unsolo loop for each selected track.
    cfg["app"] carries the AX app reference so this function needs no closure.
    """
    app          = cfg["app"]
    selected     = cfg["tracks"]
    all_tracks   = cfg.get("all_tracks", selected)
    custom_names = cfg.get("custom_names", [""] * len(selected))

    # Resolve the base name for each track (custom name wins over track name),
    # then optionally apply deduplication suffixes (_1, _2 …) to collisions.
    base_names = [cn or t["name"] for t, cn in zip(selected, custom_names)]
    if cfg.get("deduplicate_names"):
        from collections import Counter
        counts   = Counter(base_names)
        seen     = {}
        deduped  = []
        for name in base_names:
            if counts[name] > 1:
                idx = seen.get(name, 1)
                seen[name] = idx + 1
                deduped.append(f"{name}_{idx}")
            else:
                deduped.append(name)
        base_names = deduped

    print(f"\nBouncing {len(selected)} track(s):")
    for i, (t, name) in enumerate(zip(selected, base_names)):
        fn = build_filename(
            cfg["prefix"], cfg["suffix"],
            cfg["start"] + i, cfg["padding"],
            name, cfg["number_first"],
        )
        print(f"  {fn}.wav")

    activate()
    time.sleep(0.5)
    focus_arrange_window(app)
    time.sleep(0.2)
    home_to_top(track_count=len(all_tracks))
    current_position = 0  # 0-based visible-list position; home_to_top() lands here

    errors    = []
    completed = 0
    for i, (track, base_name) in enumerate(zip(selected, base_names)):
        if stop_event.is_set():
            break

        number   = cfg["start"] + i
        filename = build_filename(
            cfg["prefix"], cfg["suffix"],
            number, cfg["padding"],
            base_name, cfg["number_first"],
        )
        print(f"\n[{i + 1}/{len(selected)}] {track['name']} → {filename}.wav" + (f"  (deduped: {base_name})" if base_name != track["name"] else ""))

        print("  Soloing...")
        current_position = solo_track(app, track, current_position)

        print("  Opening bounce dialog...")
        activate()
        trigger_bounce(app)

        print("  Confirming bounce options...")
        if not confirm_bounce_options(app, settings=cfg.get("bounce_settings")):
            print("  ERROR: bounce options dialog not found.")
            errors.append(f"{track['name']}: options dialog failed")
            clear_solo(app)
            continue

        print(f"  Entering filename: {filename}")
        if not enter_filename_and_bounce(app, filename, cfg.get("output_folder", "")):
            print("  ERROR: save dialog not found.")
            errors.append(f"{track['name']}: save dialog failed")
            clear_solo(app)
            continue

        print("  Waiting for bounce to complete...")
        wait_for_bounce_complete(app)

        print("  Unsoloing...")
        clear_solo(app)  # activates Logic + focuses arrange window internally

        # Re-home after each bounce — the arrange click in clear_solo may have
        # moved the track selection, so reset to a known position 0.
        home_to_top(track_count=len(all_tracks))
        current_position = 0

        completed += 1

    if stop_event.is_set():
        clear_solo(app)
        print(f"\nStopped after {completed}/{len(selected)} track(s) completed.")
    else:
        print("\n" + "=" * 50)
        if errors:
            print(f"Completed with {len(errors)} error(s):")
            for e in errors:
                print(f"  ✗ {e}")
        else:
            print(f"✓ Done — {completed} file(s) bounced.")
        print("=" * 50)

    return completed, errors


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

def main():
    # BouncerUI opens the window immediately in loading state, starts the
    # background loader, and transitions in-place when tracks are ready.
    BouncerUI(loader_fn=_loader, bounce_fn=run_bounce)


if __name__ == "__main__":
    try:
        main()
    except SystemExit:
        raise
    except Exception:
        tb = traceback.format_exc()
        print(tb, file=sys.stderr)
        try:
            root = tk.Tk()
            root.withdraw()
            messagebox.showerror(
                "Unexpected Error",
                f"An unexpected error occurred:\n\n{tb}",
            )
            root.destroy()
        except Exception:
            pass
        sys.exit(1)
