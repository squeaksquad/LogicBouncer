"""
bouncer/ax.py
Low-level macOS Accessibility API helpers.
No Logic-specific knowledge lives here.
"""

import sys
from typing import Optional

try:
    from ApplicationServices import (
        AXUIElementCreateApplication,
        AXUIElementCopyAttributeValue,
        AXUIElementSetAttributeValue,
        AXUIElementCopyActionNames,
        AXUIElementPerformAction,
        AXValueGetValue,
        kAXErrorSuccess,
        kAXValueCGPointType,
        kAXValueCGSizeType,
    )
    from Cocoa import NSWorkspace
except ImportError:
    print("ERROR: pyobjc not available.")
    print("Run: pip install pyobjc-framework-ApplicationServices")
    sys.exit(1)


# ---------------------------------------------------------------------------
# Attribute access
# ---------------------------------------------------------------------------

def ax_get(el, attr):
    """Return the value of an AX attribute, or None on failure."""
    err, val = AXUIElementCopyAttributeValue(el, attr, None)
    return val if err == kAXErrorSuccess else None


def ax_set(el, attr, value) -> bool:
    """Set an AX attribute value. Returns True on success."""
    return AXUIElementSetAttributeValue(el, attr, value) == kAXErrorSuccess


def ax_press(el):
    """Perform AXPress action on an element."""
    AXUIElementPerformAction(el, "AXPress")


def ax_actions(el) -> list[str]:
    """Return all action names available on an element."""
    err, acts = AXUIElementCopyActionNames(el, None)
    return list(acts) if err == kAXErrorSuccess and acts else []


# ---------------------------------------------------------------------------
# Tree search
# ---------------------------------------------------------------------------

def ax_find_all(el, role=None, desc=None, desc_exact=None, title=None,
                identifier=None, max_depth=10, _depth=0) -> list:
    """Recursively find all elements matching the given criteria."""
    if _depth > max_depth:
        return []

    el_role  = ax_get(el, "AXRole") or ""
    el_desc  = ax_get(el, "AXDescription") or ""
    el_title = ax_get(el, "AXTitle") or ""
    el_id    = ax_get(el, "AXIdentifier") or ""

    match = True
    if role       and el_role  != role:         match = False
    if desc       and desc      not in el_desc: match = False
    if desc_exact and el_desc  != desc_exact:   match = False
    if title      and el_title != title:        match = False
    if identifier and el_id    != identifier:   match = False

    results = []
    if match and any([role, desc, desc_exact, title, identifier]):
        results.append(el)

    for child in ax_get(el, "AXChildren") or []:
        results.extend(ax_find_all(
            child, role=role, desc=desc, desc_exact=desc_exact,
            title=title, identifier=identifier,
            max_depth=max_depth, _depth=_depth + 1,
        ))
    return results


def ax_find_first(el, role=None, desc=None, desc_exact=None, title=None,
                   identifier=None, max_depth=10, _depth=0):
    """Return the first matching element, or None. True early-exit search —
    does not walk the rest of the tree once a match is found."""
    if _depth > max_depth:
        return None

    el_role  = ax_get(el, "AXRole") or ""
    el_desc  = ax_get(el, "AXDescription") or ""
    el_title = ax_get(el, "AXTitle") or ""
    el_id    = ax_get(el, "AXIdentifier") or ""

    match = True
    if role       and el_role  != role:         match = False
    if desc       and desc      not in el_desc: match = False
    if desc_exact and el_desc  != desc_exact:   match = False
    if title      and el_title != title:        match = False
    if identifier and el_id    != identifier:   match = False

    if match and any([role, desc, desc_exact, title, identifier]):
        return el

    for child in ax_get(el, "AXChildren") or []:
        result = ax_find_first(
            child, role=role, desc=desc, desc_exact=desc_exact,
            title=title, identifier=identifier,
            max_depth=max_depth, _depth=_depth + 1,
        )
        if result is not None:
            return result
    return None


def ax_walk(el, predicate, max_depth=15, _depth=0):
    """Walk the tree and return the first element where predicate(el) is True."""
    if _depth > max_depth:
        return None
    if predicate(el):
        return el
    for child in ax_get(el, "AXChildren") or []:
        result = ax_walk(child, predicate, max_depth, _depth + 1)
        if result is not None:
            return result
    return None


def ax_walk_collect(el, predicate, max_depth=15, _depth=0, _results=None):
    """Walk the tree and collect all elements where predicate(el) is True."""
    if _results is None:
        _results = []
    if _depth > max_depth:
        return _results
    if predicate(el):
        _results.append(el)
        return _results  # don't recurse into matched elements
    for child in ax_get(el, "AXChildren") or []:
        ax_walk_collect(child, predicate, max_depth, _depth + 1, _results)
    return _results


# ---------------------------------------------------------------------------
# Geometry
# ---------------------------------------------------------------------------

def ax_center(el) -> Optional[tuple[int, int]]:
    """Return (x, y) screen center of an element, or None."""
    p = ax_get(el, "AXPosition")
    s = ax_get(el, "AXSize")
    if p is None or s is None:
        return None
    try:
        ok1, pos  = AXValueGetValue(p, kAXValueCGPointType, None)
        ok2, size = AXValueGetValue(s, kAXValueCGSizeType,  None)
        if not ok1 or not ok2:
            return None
        return (int(pos.x + size.width / 2), int(pos.y + size.height / 2))
    except Exception:
        return None


def ax_origin(el) -> Optional[tuple[int, int]]:
    """Return (x, y) top-left origin of an element, or None."""
    p = ax_get(el, "AXPosition")
    if p is None:
        return None
    try:
        ok, pos = AXValueGetValue(p, kAXValueCGPointType, None)
        return (int(pos.x), int(pos.y)) if ok else None
    except Exception:
        return None


# ---------------------------------------------------------------------------
# App connection
# ---------------------------------------------------------------------------

def app_for_pid(pid: int):
    """Return an AXUIElement for the given PID."""
    return AXUIElementCreateApplication(pid)


def find_pid(bundle_id: str) -> Optional[int]:
    """Find the PID of a running app by bundle ID."""
    for app in NSWorkspace.sharedWorkspace().runningApplications():
        if app.bundleIdentifier() == bundle_id:
            return app.processIdentifier()
    return None
