# Next session plan

## 0. REGRESSION — double-click rename is broken (P0) — FIXED 2026-07-02

Fixed in bouncer/ui.py's `_click_outside_edit`; verified by two new
checks in tests/ui_smoketest.py (24 checks, all green). Details below
kept for reference.

Introduced in 536fc08 by the click-outside-cancels-edit feature.
On a double-click, Tk fires BOTH `<Button-1>` (root bindtag →
`_click_outside_edit`) and `<Double-Button-1>` (label → starts the
edit) for the same press. The edit starts and is immediately cancelled
by the root handler, because event.widget is the label, not the entry.

Fix in `_click_outside_edit` (bouncer/ui.py): don't cancel when
event.widget is one of the editing row's own edit-trigger widgets
(name_frame / name_label / orig_label), e.g.:

    for row in self.rows:
        if not row["editing"]:
            continue
        own = (row["name_entry"], row["name_label"],
               row["orig_label"], row["name_entry"].master)
        if event.widget not in own:
            self._cancel_name_edit(row)

Then extend tests/ui_smoketest.py: simulate the double-click ordering
(call `_start_name_edit(r)` then `_click_outside_edit(event with
widget=r["name_label"])` → edit must still be active; with
widget=self.root → must cancel). The existing "click outside cancels
edit" check missed this because it never used a row-label widget.

Status: v1.4.0 is built, notarized, installed to /Applications, and on
~/Desktop as LogicBouncer-1.4.0.dmg. Bounce Settings was field-tested:
the dialog appears, sample rate change applied correctly in Logic's
bounce dialog. Two issues observed in that real-world run, plus tooling
notes.

## 1. Fix: ~20 s delay before clicking Bounce in the save panel (P1) — FIXED 2026-07-02

Applied: `ax_find_first` in bouncer/ax.py is now a true early-exit
search; `enter_filename_and_bounce` tries `AXFocusedUIElement` for the
filename field and the panel's `AXDefaultButton` for the Bounce button
before falling back to tree walks; `_confirm_replace` bails as soon as
no save-panel window remains instead of polling the full timeout;
timing prints added around each step. Not yet field-tested against a
real bounce — Bryan noted the delay scales with folder size (small
folders were already fast), consistent with the tree-walk diagnosis.

Original description below for reference:

Observed: after the bounce options dialog is confirmed, the save panel
sits open ~20 s before the tool enters the filename / clicks Bounce.
It does complete successfully.

Root cause (high confidence): `ax_find_first()` in bouncer/ax.py calls
`ax_find_all()`, which recursively walks the ENTIRE AX tree with no
early exit — even after the first match is found. The user's save panel
was in expanded list view showing hundreds of Desktop files, so
`enter_filename_and_bounce()` walks thousands of AX elements TWICE
(once for `saveAsNameTextField`, once for the `OKButton`).

Fixes, in order of value:
- Make `ax_find_first` a true early-exit search (return on first match)
  instead of delegating to `ax_find_all`.
- Get the Bounce button via the panel's `AXDefaultButton` attribute
  (save panels expose it directly) instead of a tree walk; keep the
  identifier walk as fallback.
- Try `AXFocusedUIElement` for the filename field first — the save
  panel opens with the name field focused; verify role/identifier, fall
  back to the (now early-exit) walk.
- `_confirm_replace()` in bounce.py: skip its 2 s polling loop entirely
  when no window with a "save-panel" identifier exists anymore.
- Add step timing prints (behind a DEBUG flag or always, they're cheap)
  so a slow step is diagnosable from the console next time.

## 2. Fix: Bounce Settings dialog flashes top-left before centering (P2) — FIXED 2026-07-02

Both `_show_bounce_settings()` and `_show_clean_preview()` in
bouncer/ui.py now call `dlg.withdraw()` right after creating the
Toplevel and `dlg.deiconify()` right after setting geometry.

## 3. Verify after fixes, then rebuild as 1.4.1

- Run `~/logic-bouncer-env/bin/python3 tests/ui_smoketest.py`
  (22 checks; keep it green, extend it for new behavior).
- Rebuild/notarize via `PATH="$HOME/logic-bouncer-env/bin:$PATH" bash
  build.sh`, install with `ditto dist/LogicBouncer.app
  /Applications/LogicBouncer.app`, sanity-launch via `open`.
- Ask Bryan to re-test on a real project: save-panel delay should drop
  from ~20 s to ~1–2 s even with a huge file browser open.

## Backlog / not yet done

- Friend's frozen-track report: the fixes from the stability pass
  (menu-driven bounce trigger, verified solo, wait-for-progress-window)
  shipped in 1.3.1+ but the friend hasn't re-tested yet. If his issue
  persists, check his freeze mode ("Source Only" freeze + solo mutes
  the side-chain source → compressor gets no key signal; no bouncer can
  fix that — needs "Pre Fader" freeze or soloing the side-chain source
  too).
- Bounce Settings only sets Realtime/Offline, file type, bit depth,
  sample rate, normalize, audio tail, tempo info. Not covered:
  Destination format checkboxes (MP3/M4A), Dithering, Format
  (Interleaved/Split), Start/End range, Surround.

## Build pipeline facts (also see build.sh)

- venv: ~/logic-bouncer-env (Python 3.12.13, PyInstaller 6.19.0)
- Signing identity pinned by SHA-1 hash in build.sh (two same-named
  Developer ID certs exist; the newer expires 2031-05-30)
- Notary keychain profile: rew2mio-notary; submit has --timeout 15m
  because one upload hung indefinitely on a stalled connection
- argv_emulation must stay False in LogicBouncer.spec (Tk 9 + Apple
  Events in the bootloader = NSMenuItem assertion crash on Finder
  launch)
