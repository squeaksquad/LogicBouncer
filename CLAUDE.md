# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Overview

LogicBouncer is a macOS Python tool that automates batch-bouncing tracks in Logic Pro. It reads the Logic Pro arrange window via the macOS Accessibility API, presents a Tkinter UI for track selection and filename configuration, then drives the Logic Pro bounce dialog programmatically for each selected track.

## Setup & Running

```bash
pip install pyobjc-framework-ApplicationServices
brew install python-tk@3.12
python3 main.py
```

**Prerequisites:** Logic Pro must be running with a project open. The terminal or app must have Accessibility permissions (System Settings > Privacy & Security > Accessibility).

UI smoke tests: `python3 tests/ui_smoketest.py`. Release build: `bash build.sh` (see README).

## Architecture

Five modules with no circular dependencies (`bouncer/updates.py` checks GitHub Releases for a newer version via /usr/bin/curl; version lives in `bouncer/__init__.py`):

- **`bouncer/ax.py`** — Pure macOS Accessibility API abstraction. Functions for attribute access (`ax_get`, `ax_press`), UI tree search (`ax_find_all`, `ax_find_first`, `ax_walk`), geometry (`ax_center`, `ax_origin`), and process lookup (`app_for_pid`, `find_pid`). Knows nothing about Logic Pro.

- **`bouncer/logic.py`** — All Logic Pro UI knowledge. Connects to the Logic Pro process, reads tracks from the arrange window (classifying them as 'track', 'folder', or 'aux' — header controls first, then "has regions" since Logic hides R/I on tracks with no input), navigates the track list via arrow keys, and engages/clears solo (header Solo button via AX with verification; S key / Option+S as fallback). Delegates all raw AX calls to `ax.py`.

- **`bouncer/bounce.py`** — Bounce dialog orchestration and filename generation. Triggers bounce via the File ▸ Bounce menu item (AX press; Cmd+B keystroke fallback — a raw keystroke runs whatever the user's key commands bind it to), verifies the options dialog is Bounce-titled before clicking OK, applies user-chosen bounce settings inside it (popups identified by their current value — the value spaces are disjoint; "Keep current" options are never touched), enters filenames via AppleScript with an AXValue readback/fallback, auto-confirms the file-replace sheet, and waits for both the save panel and the bounce progress window to close. Filename builder supports prefix/suffix/number/padding options and sanitizes track names.

- **`bouncer/ui.py`** — Tkinter GUI (500×680px, fixed dark theme with a forced dark titlebar; native tk.Buttons are replaced by the custom canvas-drawn `RoundButton` because aqua buttons can't be themed). Presents checkboxes for track selection with drag-to-reorder and hover highlight, filter buttons (All/None/Child tracks only/Smart select), naming configuration fields, a Bounce Settings dialog (file type/bit depth/sample rate/mode/normalize/tail/tempo, all defaulting to "Keep current"), and a live filename preview. Returns a dict `{tracks, prefix, suffix, start, padding, number_first, …}` or `None` if cancelled.

**`main.py`** orchestrates the workflow: connect → read tracks (before activating Logic, to avoid stale AX elements) → show UI → loop: solo, bounce, wait, unsolo → report errors.

## Key Design Constraints

- **Read tracks before `activate()`**: AX element references go stale after window focus changes. `get_tracks()` must be called before `activate()` brings Logic to the foreground.
- **AppleScript for text input**: `osascript` is used to type filenames into the save panel — more reliable than AX for text field interaction.
- **Dialog detection uses polling**: No event-driven callbacks; `_wait_for_window()` polls on a short interval with timeouts (10s for dialogs, 10min for bounce completion).
- **Error recovery**: The main loop catches per-track errors, continues to the next track, and reports all failures at the end.
- **Solo is verified, not fire-and-forget**: `solo_track()` presses the track header's Solo AXCheckBox (re-fetched fresh) and verifies its value, falling back to the S keystroke only when the header hides Solo buttons; `clear_solo()` verifies no solos remain after Option+S. This avoids toggle inversion and accidental *region* solo.
- **Completion means the progress window is gone**: Logic closes the save panel immediately on Bounce; a realtime bounce keeps rendering behind a progress window. Unsoloing before that window closes would corrupt the audio.
