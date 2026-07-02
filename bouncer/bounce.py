"""
bouncer/bounce.py
Handles Logic's bounce dialogs and filename generation.
No UI knowledge, no track knowledge — just dialog driving and naming.
"""

import re
import time
import subprocess

from .ax import ax_get, ax_set, ax_press, ax_find_first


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


def confirm_bounce_options(app, timeout=10.0) -> bool:
    """
    Wait for Logic's bounce options dialog and click OK.
    Leaves all format/quality settings as-is.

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
    panel = _wait_for_window(app, identifier="save-panel", timeout=timeout)
    if panel is None:
        panel = _wait_for_window(app, title_contains="Bounce", timeout=5)
    if panel is None:
        return False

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

    name_field = ax_find_first(
        panel, role="AXTextField", identifier="saveAsNameTextField"
    )
    if name_field is None:
        return False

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

    btn = ax_find_first(panel, role="AXButton", identifier="OKButton")
    if btn is None:
        btn = ax_find_first(panel, role="AXButton", title="Bounce")
    if btn is None:
        return False

    ax_press(btn)
    time.sleep(BOUNCE_SETTLE)
    _confirm_replace(app)
    return True


def _confirm_replace(app, timeout=2.0) -> bool:
    """If a 'file already exists' sheet appears on the save panel, confirm
    the replacement so an existing file doesn't stall the whole run."""
    deadline = time.time() + timeout
    while time.time() < deadline:
        for w in ax_get(app, "AXWindows") or []:
            wid = ax_get(w, "AXIdentifier") or ""
            if "save-panel" not in wid:
                continue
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
