"""
bouncer/bounce.py
Handles Logic's bounce dialogs and filename generation.
No UI knowledge, no track knowledge — just dialog driving and naming.
"""

import re
import time
import subprocess

from .ax import ax_get, ax_set, ax_press, ax_find_first, ax_find_all


BOUNCE_SETTLE = 0.5
BOUNCE_POLL   = 0.5


# ---------------------------------------------------------------------------
# Filename builder
# ---------------------------------------------------------------------------

def build_filename(
    prefix: str,
    suffix: str,
    number: int,
    padding: int,
    track_name: str,
    number_first: bool = False,
) -> str:
    """
    Build an output filename from components.

    number_first=False:  {prefix}_{number}_{name}_{suffix}
    number_first=True:   {number}_{prefix}_{name}_{suffix}
    """
    num_str   = str(number).zfill(padding)
    safe_name = re.sub(r'[\\/*?:"<>|]', "_", track_name)

    if number_first:
        parts = [num_str]
        if prefix:
            parts.append(prefix)
        parts.append(safe_name)
    else:
        parts = []
        if prefix:
            parts.append(prefix)
        parts.append(num_str)
        parts.append(safe_name)

    name = "_".join(parts)
    if suffix:
        name += f"_{suffix}"
    return name


# ---------------------------------------------------------------------------
# Dialog helpers
# ---------------------------------------------------------------------------

def _wait_for_window(app, title_contains=None, identifier=None, timeout=15.0):
    """Poll until a matching window appears, return it or None."""
    deadline = time.time() + timeout
    while time.time() < deadline:
        for w in ax_get(app, "AXWindows") or []:
            t   = ax_get(w, "AXTitle") or ""
            wid = ax_get(w, "AXIdentifier") or ""
            if title_contains and title_contains in t:
                return w
            if identifier and identifier in wid:
                return w
        time.sleep(BOUNCE_POLL)
    return None


def _trigger_bounce_via_menu(app) -> bool:
    """Press File ▸ Bounce ▸ Project or Section… directly via AX.

    A Cmd+B keystroke runs whatever the user's key commands bind it to — a
    remapped setup can silently invoke a region/file-level export that skips
    channel-strip processing. The menu item always invokes the real bounce.
    Returns False when the menu can't be resolved (e.g. localized UI).
    """
    menubar = ax_get(app, "AXMenuBar")
    if menubar is None:
        return False
    menus = ax_get(menubar, "AXChildren") or []
    file_menu = next(
        (m for m in menus if (ax_get(m, "AXTitle") or "") == "File"),
        # Apple, <app>, File — same position on localized systems
        menus[2] if len(menus) > 2 else None,
    )
    if file_menu is None:
        return False
    inner = (ax_get(file_menu, "AXChildren") or [None])[0]
    if inner is None:
        return False

    for item in ax_get(inner, "AXChildren") or []:
        if "bounce" not in (ax_get(item, "AXTitle") or "").lower():
            continue
        if ax_get(item, "AXEnabled") is False:
            return False
        sub = (ax_get(item, "AXChildren") or [None])[0]
        if sub is None:
            ax_press(item)  # older versions: a single "Bounce…" item
            return True
        for si in ax_get(sub, "AXChildren") or []:
            st = (ax_get(si, "AXTitle") or "").lower()
            if "project" in st or "section" in st:
                if ax_get(si, "AXEnabled") is False:
                    return False
                ax_press(si)
                return True
        return False  # submenu present but no recognizable item — don't guess
    return False


def trigger_bounce(app=None):
    """Open Logic's bounce dialog — File menu first, Cmd+B as fallback."""
    if app is not None and _trigger_bounce_via_menu(app):
        time.sleep(BOUNCE_SETTLE)
        return
    if app is not None:
        print("  NOTE: File ▸ Bounce menu not found, falling back to Cmd+B.")
    subprocess.run(
        ["osascript", "-e",
         'tell application "System Events" to keystroke "b" using command down'],
        capture_output=True,
    )
    time.sleep(BOUNCE_SETTLE)


# Each popup in Logic's bounce dialog is identified by its CURRENT value:
# the value spaces below are mutually disjoint, so whichever space the
# popup's value belongs to tells us which setting it controls. This avoids
# depending on label text/positions, which vary across Logic versions.
POPUP_VALUE_SPACES = {
    "file_type":   ("WAVE", "AIFF", "CAF"),
    "bit_depth":   ("8-bit", "16-bit", "24-bit", "32-bit Float"),
    "sample_rate": ("44.1 kHz", "48 kHz", "88.2 kHz", "96 kHz",
                    "176.4 kHz", "192 kHz"),
    "mode":        ("Realtime", "Offline"),
    "normalize":   ("Off", "Overload Protection Only", "On"),
}

CHECKBOX_TITLES = {
    "audio_tail": "Include Audio Tail",
    "tempo_info": "Include Tempo Information",
}


def _norm(s) -> str:
    return re.sub(r"\s+", "", str(s)).lower()


def _find_popup_for(win, key):
    space = {_norm(v) for v in POPUP_VALUE_SPACES[key]}
    for p in ax_find_all(win, role="AXPopUpButton", max_depth=8):
        if _norm(ax_get(p, "AXValue") or "") in space:
            return p
    return None


def _set_popup(popup, target) -> bool:
    """Open a popup and pick the menu item matching target. Exact match
    wins; else prefix match (so '32-bit Float' matches '32-bit …')."""
    if _norm(ax_get(popup, "AXValue") or "") == _norm(target):
        return True
    ax_press(popup)
    time.sleep(0.4)
    menu  = ax_find_first(popup, role="AXMenu", max_depth=2)
    items = ax_find_all(menu, role="AXMenuItem", max_depth=2) if menu else []
    tnorm   = _norm(target)
    tprefix = _norm(target.split()[0])
    best = None
    for item in items:
        t = _norm(ax_get(item, "AXTitle") or "")
        if t == tnorm:
            best = item
            break
        if best is None and t.startswith(tprefix):
            best = item
    if best is None:
        subprocess.run(  # close the open menu without selecting anything
            ["osascript", "-e",
             'tell application "System Events" to key code 53'],
            capture_output=True)
        return False
    ax_press(best)
    time.sleep(0.3)
    return _norm(ax_get(popup, "AXValue") or "") == _norm(target)


def _set_checkbox(win, title_contains: str, desired: bool) -> bool:
    want = title_contains.lower()
    for cb in ax_find_all(win, role="AXCheckBox", max_depth=8):
        label = ((ax_get(cb, "AXTitle") or "") + " "
                 + (ax_get(cb, "AXDescription") or "")).lower()
        if want in label:
            if bool(ax_get(cb, "AXValue")) != desired:
                ax_press(cb)
                time.sleep(0.2)
            return True
    return False


def _apply_bounce_settings(win, settings: dict) -> None:
    """Best-effort: set the user's chosen options in Logic's bounce dialog.
    Only keys present in settings are touched; failures are logged and never
    abort the bounce. Popups first — changing Mode can enable/disable the
    checkboxes."""
    for key in POPUP_VALUE_SPACES:
        target = settings.get(key)
        if not target:
            continue
        # Re-find fresh each time: changing one popup can rebuild the dialog
        popup = _find_popup_for(win, key)
        if popup is None or not _set_popup(popup, target):
            print(f"  WARNING: could not set {key} to {target!r} "
                  f"in the bounce dialog.")
        else:
            time.sleep(0.2)
    for key, title in CHECKBOX_TITLES.items():
        value = settings.get(key)
        if value not in ("On", "Off"):
            continue
        if not _set_checkbox(win, title, value == "On"):
            print(f"  WARNING: checkbox {title!r} not found "
                  f"in the bounce dialog.")


def confirm_bounce_options(app, timeout=10.0, settings=None) -> bool:
    """
    Wait for Logic's bounce options dialog, apply any user-chosen settings
    (see _apply_bounce_settings), and click OK. Settings not present in
    `settings` are left exactly as-is.

    Only a window whose title looks like the bounce dialog is confirmed
    immediately. Other OK-bearing windows (an unfreeze prompt, a stray
    alert, a different export dialog) get a grace period first so the real
    dialog can appear, and are loudly logged if we end up clicking them —
    blindly confirming the first OK button found can alter the project.
    Returns True on success.
    """
    deadline  = time.time() + timeout
    grace_end = time.time() + 3.0
    seen_titles = set()
    while time.time() < deadline:
        fallback = None
        for w in ax_get(app, "AXWindows") or []:
            ok = ax_find_first(w, role="AXButton", title="OK", max_depth=3)
            if ok is None:
                continue
            title = ax_get(w, "AXTitle") or ""
            if "bounc" in title.lower():
                if settings:
                    _apply_bounce_settings(w, settings)
                    ok = ax_find_first(w, role="AXButton", title="OK",
                                       max_depth=3) or ok
                ax_press(ok)
                time.sleep(BOUNCE_SETTLE)
                return True
            seen_titles.add(title or "<untitled>")
            if fallback is None:
                fallback = (ok, title)
        if fallback is not None and time.time() >= grace_end:
            ok, title = fallback
            print(f"  WARNING: no Bounce-titled dialog appeared; "
                  f"clicking OK in window titled {title!r}.")
            ax_press(ok)
            time.sleep(BOUNCE_SETTLE)
            return True
        time.sleep(BOUNCE_POLL)
    if seen_titles:
        print(f"  Dialogs seen while waiting for bounce options: "
              f"{sorted(seen_titles)}")
    return False


def enter_filename_and_bounce(app, filename: str, output_folder: str = "", timeout=10.0) -> bool:
    """
    Wait for the save panel, optionally navigate to output_folder,
    enter the filename, and click Bounce.
    Returns True on success.
    """
    t0 = time.time()
    panel = _wait_for_window(app, identifier="save-panel", timeout=timeout)
    if panel is None:
        panel = _wait_for_window(app, title_contains="Bounce", timeout=5)
    if panel is None:
        return False
    print(f"  [timing] save panel appeared: {time.time() - t0:.2f}s")

    if output_folder:
        safe_folder = output_folder.replace("\\", "\\\\").replace('"', '\\"')
        subprocess.run(["osascript", "-e", f"""
            tell application "System Events"
                keystroke "g" using {{command down, shift down}}
                delay 0.5
                keystroke "{safe_folder}"
                delay 0.1
                keystroke return
            end tell
        """], capture_output=True)
        time.sleep(0.5)

    # The save panel opens with the filename field already focused — try
    # that direct path before falling back to a (now early-exit) tree walk.
    t1 = time.time()
    focused = ax_get(app, "AXFocusedUIElement")
    if (focused is not None
            and ax_get(focused, "AXRole") == "AXTextField"
            and ax_get(focused, "AXIdentifier") == "saveAsNameTextField"):
        name_field = focused
    else:
        name_field = ax_find_first(
            panel, role="AXTextField", identifier="saveAsNameTextField"
        )
    if name_field is None:
        return False
    print(f"  [timing] found name field: {time.time() - t1:.2f}s")

    ax_press(name_field)
    time.sleep(0.2)

    safe = filename.replace("\\", "\\\\").replace('"', '\\"')
    subprocess.run(["osascript", "-e", f"""
        tell application "System Events"
            keystroke "a" using command down
            delay 0.1
            keystroke "{safe}"
        end tell
    """], capture_output=True)
    time.sleep(0.3)

    # Verify the field actually holds the filename — keystrokes can be
    # garbled by focus changes or keyboard layouts. Fall back to setting
    # AXValue directly.
    typed = ax_get(name_field, "AXValue") or ""
    if typed != filename:
        ax_set(name_field, "AXValue", filename)
        time.sleep(0.2)
        typed = ax_get(name_field, "AXValue") or ""
        if typed != filename:
            print(f"  WARNING: filename field reads {typed!r}, "
                  f"expected {filename!r} — continuing anyway.")

    t2 = time.time()
    btn = ax_get(panel, "AXDefaultButton")
    if btn is None:
        btn = ax_find_first(panel, role="AXButton", identifier="OKButton")
    if btn is None:
        btn = ax_find_first(panel, role="AXButton", title="Bounce")
    if btn is None:
        return False
    print(f"  [timing] found bounce button: {time.time() - t2:.2f}s")

    ax_press(btn)
    time.sleep(BOUNCE_SETTLE)
    _confirm_replace(app)
    return True


def _confirm_replace(app, timeout=2.0) -> bool:
    """If a 'file already exists' sheet appears on the save panel, confirm
    the replacement so an existing file doesn't stall the whole run."""
    deadline = time.time() + timeout
    while time.time() < deadline:
        save_panels = [
            w for w in ax_get(app, "AXWindows") or []
            if "save-panel" in (ax_get(w, "AXIdentifier") or "")
        ]
        if not save_panels:
            # Bounce already closed the save panel — no replace sheet to
            # confirm, so don't burn the rest of the timeout polling.
            return False
        for w in save_panels:
            for title in ("Replace", "Overwrite"):
                btn = ax_find_first(w, role="AXButton", title=title, max_depth=5)
                if btn is not None:
                    print("  Replacing existing file.")
                    ax_press(btn)
                    time.sleep(BOUNCE_SETTLE)
                    return True
        time.sleep(0.3)
    return False


def wait_for_bounce_complete(app, timeout=600.0) -> bool:
    """
    Wait for Logic to finish bouncing.

    Logic closes the save panel the moment Bounce is clicked, then runs the
    bounce behind a progress window — a realtime bounce runs for the length
    of the project. Returning when the save panel closes is not enough:
    unsoloing while the bounce is still rendering un-mutes the other tracks
    and corrupts the audio. So wait for the save panel AND any bounce
    progress window to disappear.
    Returns True when done, False on timeout.
    """
    time.sleep(1.0)
    deadline = time.time() + timeout
    while time.time() < deadline:
        busy = False
        for w in ax_get(app, "AXWindows") or []:
            wid = ax_get(w, "AXIdentifier") or ""
            if "save-panel" in wid:
                busy = True
                break
            # The bounce progress dialog is a small window (often untitled
            # or titled "Bouncing…") containing a progress indicator. The
            # main arrange window is title-matched only together with the
            # indicator check so a project literally named "Bounce…" can't
            # keep us waiting forever.
            title = (ax_get(w, "AXTitle") or "").strip()
            has_progress = ax_find_first(
                w, role="AXProgressIndicator", max_depth=4
            ) is not None
            if has_progress and (not title or "bounc" in title.lower()):
                busy = True
                break
        if not busy:
            return True
        time.sleep(BOUNCE_POLL)
    return False
