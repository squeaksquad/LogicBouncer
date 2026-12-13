"""
bouncer/logic.py
Everything that knows about Logic Pro's UI structure:
track discovery, window focus, solo navigation.
"""

import os
import re
import time
import subprocess
from typing import Optional

from .ax import (
    ax_get, ax_press, ax_walk, ax_walk_collect,
    ax_origin, find_pid, app_for_pid,
)

BUNDLE_ID = "com.apple.logic10"
TRACK_RE  = re.compile(r'^Track (\d+) \u201c(.+)\u201d$')


# ---------------------------------------------------------------------------
# Connection
# ---------------------------------------------------------------------------

def connect() -> tuple:
    """
    Find Logic Pro and return (pid, ax_app).
    Raises RuntimeError if Logic is not running.
    """
    pid = find_pid(BUNDLE_ID)
    if pid is None:
        raise RuntimeError("Logic Pro is not running.")
    return pid, app_for_pid(pid)


def activate():
    """Bring Logic Pro to the foreground."""
    subprocess.run(
        ["osascript", "-e", 'tell application "Logic Pro" to activate'],
        capture_output=True,
    )
    time.sleep(0.4)


# ---------------------------------------------------------------------------
# Track discovery
# ---------------------------------------------------------------------------

def _is_tracks_header(el) -> bool:
    return (
        (ax_get(el, "AXRole") or "") == "AXGroup"
        and (ax_get(el, "AXDescription") or "") == "Tracks header"
    )


def _is_layout_item(el) -> bool:
    return (ax_get(el, "AXRole") or "") == "AXLayoutItem"


def _dump_track_children(item, label: str = "") -> None:
    """Print AX children of a track item for diagnostic inspection."""
    children = ax_get(item, "AXChildren") or []
    prefix = f"[debug] {label} " if label else "[debug] "
    print(f"{prefix}({len(children)} children):")
    for i, c in enumerate(children):
        role  = ax_get(c, "AXRole") or ""
        desc  = ax_get(c, "AXDescription") or ""
        title = ax_get(c, "AXTitle") or ""
        value = ax_get(c, "AXValue")
        print(f"  [{i}] role={role!r:30s} desc={desc!r:45s} title={title!r} value={value!r}")


def _is_tracks_contents(el) -> bool:
    return (
        (ax_get(el, "AXRole") or "") == "AXGroup"
        and (ax_get(el, "AXDescription") or "") == "Tracks contents"
    )


def _region_counts(window) -> dict:
    """Map each track's AXDescription to the number of regions on it.

    The Tracks contents area has one AXLayoutArea per track (same description
    as the header item), whose AXLayoutItem children are the track's regions,
    including ones scrolled out of view horizontally.
    """
    contents = ax_walk(window, _is_tracks_contents)
    if contents is None:
        return {}
    counts = {}
    for lane in ax_get(contents, "AXChildren") or []:
        desc = ax_get(lane, "AXDescription") or ""
        if desc:
            counts[desc] = sum(
                1 for c in ax_get(lane, "AXChildren") or [] if _is_layout_item(c)
            )
    return counts


def _classify_track(item, region_count: Optional[int] = None) -> str:
    """Return 'folder', 'track', or 'aux' based on the item's children.

    The header alone can't separate auxes from real tracks: Logic hides
    Record Enable / Input Monitoring on audio tracks with no input assigned,
    on instrument tracks in some setups, and on frozen tracks, leaving a
    header identical to an aux's. Checks, in order:

    1. Folder:  AXDisclosureTriangle present.
    2. Track:   Record Enable button present.
    3. Track:   A freeze control is present (frozen tracks hide Record Enable).
    4. Track:   Enable Flex checkbox present (audio tracks only).
    5. Track:   The track has at least one region. Aux, bus and output
                tracks can't hold regions.
    6. Aux:     None of the above matched. An empty audio/instrument track
                lands here too, which is harmless: it would bounce silence.
    """
    children = ax_get(item, "AXChildren") or []
    roles    = [ax_get(c, "AXRole") or ""        for c in children]
    descs    = [ax_get(c, "AXDescription") or "" for c in children]

    if "AXDisclosureTriangle" in roles:
        return "folder"
    if "Record Enable" in descs:
        return "track"
    if any("freeze" in d.lower() for d in descs):
        return "track"
    if "Enable Flex" in descs:
        return "track"
    if region_count:
        return "track"
    return "aux"


def get_tracks(app, debug: bool = False) -> list[dict]:
    """
    Return all tracks visible in Logic's arrange window as a sorted list of dicts:
      {number, name, kind, position, layout_item}
    kind is one of: 'track', 'folder', 'aux'
    position is the 0-based index in the visible list (arrow-key count from top).
    number is Logic's track number, which can have gaps when folders are collapsed.

    Pass debug=True to print each track's AX children to stdout — useful for
    diagnosing misclassified tracks (e.g. frozen audio tracks).
    """
    for w in ax_get(app, "AXWindows") or []:
        header = ax_walk(w, _is_tracks_header)
        if header is None:
            continue

        items = ax_walk_collect(header, _is_layout_item, max_depth=3)
        regions = _region_counts(w)
        tracks = []
        for item in items:
            desc = ax_get(item, "AXDescription") or ""
            m = TRACK_RE.match(desc)
            if not m:
                continue
            kind = _classify_track(item, region_count=regions.get(desc))
            if debug:
                _dump_track_children(item, label=f"Track {m.group(1)} {m.group(2)!r} → {kind}")
            tracks.append({
                "number":      int(m.group(1)),
                "name":        m.group(2),
                "kind":        kind,
                "layout_item": item,
            })

        if tracks:
            sorted_tracks = sorted(tracks, key=lambda t: t["number"])
            for i, t in enumerate(sorted_tracks):
                t["position"] = i
            return sorted_tracks

    return []


# ---------------------------------------------------------------------------
# Arrange window focus
# ---------------------------------------------------------------------------

def _find_tracks_contents(app):
    """Return the 'Tracks contents' AXGroup, or None."""
    def predicate(el):
        return (
            (ax_get(el, "AXRole") or "") == "AXGroup"
            and (ax_get(el, "AXDescription") or "") == "Tracks contents"
        )
    for w in ax_get(app, "AXWindows") or []:
        result = ax_walk(w, predicate, max_depth=12)
        if result:
            return result
    return None


def get_arrange_click_pos(app) -> Optional[tuple[int, int]]:
    """Return a safe (x, y) coordinate to click to focus the arrange window."""
    contents = _find_tracks_contents(app)
    if contents is None:
        return None
    origin = ax_origin(contents)
    if origin is None:
        return None
    return (origin[0] + 10, origin[1] + 8)


def focus_arrange_window(app):
    """Click in the arrange content area to give it keyboard focus."""
    pos = get_arrange_click_pos(app)
    if pos:
        subprocess.run(["osascript", "-e", f"""
            tell application "Logic Pro" to activate
            delay 0.2
            tell application "System Events"
                tell process "Logic Pro"
                    click at {{{pos[0]}, {pos[1]}}}
                end tell
            end tell
        """], capture_output=True)
        time.sleep(0.3)
    else:
        activate()


# ---------------------------------------------------------------------------
# Track navigation and solo
# ---------------------------------------------------------------------------

def home_to_top(track_count: int = 0):
    """Press Up arrow enough times to ensure we're at track 1.
    Logic silently ignores Up presses when already at track 1, so pressing
    more than the total track count is harmless.
    Pass track_count to ensure correctness on large projects (>200 tracks).
    """
    presses = max(track_count + 10, 200)
    keys = "\n".join(["key code 126"] * presses)
    subprocess.run(["osascript", "-e", f"""
        tell application "System Events"
            tell process "Logic Pro"
                {keys}
            end tell
        end tell
    """], capture_output=True)
    time.sleep(0.3)


def navigate_to_track(target_pos: int, current_pos: int):
    """Move track focus from current_pos to target_pos using arrow key presses.

    Both arguments are 0-based visible-list positions (not track numbers).
    Using positions avoids miscounting when collapsed folders create gaps in
    track numbers — Logic moves one row per arrow press regardless of numbering.
    """
    delta = target_pos - current_pos
    if delta == 0:
        return
    key  = "key code 125" if delta > 0 else "key code 126"
    keys = "\n".join([key] * abs(delta))
    subprocess.run(["osascript", "-e", f"""
        tell application "System Events"
            tell process "Logic Pro"
                {keys}
            end tell
        end tell
    """], capture_output=True)
    time.sleep(0.1)


def _solo_checkbox(item):
    """Return the Solo AXCheckBox child of a track layout item, or None.
    Track headers can be configured without Solo buttons, so None is normal."""
    for c in ax_get(item, "AXChildren") or []:
        if (
            (ax_get(c, "AXRole") or "") == "AXCheckBox"
            and "solo" in (ax_get(c, "AXDescription") or "").lower()
        ):
            return c
    return None


def _fresh_solo_checkbox(app, track_number: int):
    """Re-read the track list and return the Solo checkbox for track_number.
    Fetches fresh AX refs — refs captured before a focus change go stale."""
    for t in get_tracks(app):
        if t["number"] == track_number:
            return _solo_checkbox(t["layout_item"])
    return None


def solo_track(app, track: dict, current_position: int) -> int:
    """
    Navigate to a track and engage its solo state (verified when possible).
    current_position is the 0-based visible-list position currently focused.
    Returns the position now focused (for use as current_position next call).

    Prefers pressing the track header's Solo button via AX: it does not
    depend on keyboard focus, cannot toggle solo *off* when a solo was left
    over, and unlike the S key cannot engage region solo when the arrange
    click left a region selected. Falls back to the S keystroke when the
    header is configured without Solo buttons.

    The caller is responsible for ensuring the arrange window has keyboard
    focus before calling this (via activate() + focus_arrange_window()).
    Do NOT call focus_arrange_window() here — it clicks in the arrangement
    area, which can change the track selection and corrupt current_position.
    """
    navigate_to_track(track["position"], current_position)

    cb = _fresh_solo_checkbox(app, track["number"])
    if cb is not None:
        if not ax_get(cb, "AXValue"):
            ax_press(cb)
            time.sleep(0.5)
        if ax_get(cb, "AXValue"):
            return track["position"]
        print("  WARNING: Solo button press not confirmed, trying S key…")

    subprocess.run(["osascript", "-e", """
        tell application "System Events"
            tell process "Logic Pro"
                keystroke "s"
            end tell
        end tell
    """], capture_output=True)
    time.sleep(0.5)

    if cb is not None and not ax_get(cb, "AXValue"):
        print(f"  WARNING: could not verify solo on track {track['number']} "
              f"({track['name']!r}).")
    return track["position"]


def get_folder_states(app) -> dict[int, str]:
    """
    Return a dict of {track_number: "expanded" | "collapsed"} for every
    folder track currently visible in Logic's arrange window.

    Reads the AXDisclosureTriangle value from each folder's layout item:
      value 1 (truthy) → expanded  (children are visible in the arrange window)
      value 0 (falsy)  → collapsed (children are hidden)
    """
    tracks = get_tracks(app)
    states: dict[int, str] = {}
    for t in tracks:
        if t["kind"] != "folder":
            continue
        children = ax_get(t["layout_item"], "AXChildren") or []
        for c in children:
            if (ax_get(c, "AXRole") or "") == "AXDisclosureTriangle":
                val = ax_get(c, "AXValue")
                states[t["number"]] = "expanded" if val else "collapsed"
                break
    return states


def get_project_bounces_folder(app) -> Optional[str]:
    """
    Return the Bounces subfolder for the current Logic project, or None.

    Reads AXDocument from the main Logic window (returns the full path to the
    .logicx package), constructs <project_dir>/Bounces, and returns it only
    if the folder actually exists on disk.
    """
    for w in ax_get(app, "AXWindows") or []:
        doc_path = ax_get(w, "AXDocument")
        if not doc_path:
            continue
        # AXDocument may be a file:// URL or a plain path
        if doc_path.startswith("file://"):
            doc_path = doc_path[len("file://"):]
        project_dir = os.path.dirname(doc_path)
        bounces = os.path.join(project_dir, "Bounces")
        if os.path.isdir(bounces):
            return bounces
        # Return the project dir itself as a fallback so Browse opens nearby
        return project_dir
    return None


def clear_solo(app=None):
    """Option+S clears all solos.
    Activates Logic and focuses the arrange window first so the keystroke is
    not silently swallowed by a non-arrange area (e.g. after a save panel closes).
    Pass app to enable arrange-window focus; omit to fall back to activate-only.
    """
    subprocess.run(
        ["osascript", "-e", 'tell application "Logic Pro" to activate'],
        capture_output=True,
    )
    time.sleep(0.4)
    if app is not None:
        pos = get_arrange_click_pos(app)
        if pos:
            subprocess.run(["osascript", "-e", f"""
                tell application "System Events"
                    tell process "Logic Pro"
                        click at {{{pos[0]}, {pos[1]}}}
                    end tell
                end tell
            """], capture_output=True)
            time.sleep(0.3)
    subprocess.run(["osascript", "-e", """
        tell application "System Events"
            tell process "Logic Pro"
                keystroke "s" using {option down}
            end tell
        end tell
    """], capture_output=True)
    time.sleep(0.5)

    if app is not None:
        # Option+S can be swallowed or remapped — clear any solos it missed
        # by pressing the header Solo buttons directly.
        leftover = 0
        for t in get_tracks(app):
            cb = _solo_checkbox(t["layout_item"])
            if cb is not None and ax_get(cb, "AXValue"):
                ax_press(cb)
                leftover += 1
        if leftover:
            print(f"  Cleared {leftover} leftover solo(s) via Solo buttons.")
            time.sleep(0.3)
