# Logic Bouncer

Batch-bounce tracks in Logic Pro. Logic Bouncer reads the tracks in your open
project, lets you pick and name them, then solos and bounces each one through
Logic's own Bounce dialog — one file per track.

## Features

- Track list read straight from Logic's arrange window (tracks, folders, auxes)
- Select All / None / Child tracks only / Smart select
- Drag to reorder, double-click to rename, "Clean names"
- Filename prefix, suffix, numbering with padding, de-duplication
- Bounce settings override (file type, bit depth, sample rate, mode,
  normalize, audio tail, tempo info) — or keep Logic's current settings
- Custom output folder
- Checks GitHub for new releases on launch

## Install

Download the latest notarized DMG from
[Releases](https://github.com/squeaksquad/LogicBouncer/releases/latest),
drag **Logic Bouncer** to Applications, and grant it Accessibility access
(System Settings › Privacy & Security › Accessibility). Requires an Apple
Silicon Mac.

## Run from source

```bash
pip install pyobjc-framework-ApplicationServices
brew install python-tk@3.12
python3 main.py
```

Logic Pro must be running with a project open, and the terminal running
Python needs Accessibility access.

## How it works

- `bouncer/ax.py` — thin wrapper over the macOS Accessibility API
- `bouncer/logic.py` — reads and classifies Logic's tracks, drives solo
- `bouncer/bounce.py` — drives the Bounce dialog and save panel, builds filenames
- `bouncer/ui.py` — Tkinter interface
- `bouncer/updates.py` — GitHub release check

UI smoke tests (no Logic needed): `python3 tests/ui_smoketest.py`

## Building a release

`build.sh` builds with PyInstaller, signs, notarizes and packages a DMG. It
uses the maintainer's Developer ID and notary profile; change `SIGN_ID`,
`TEAM_ID` and `NOTARY_PROFILE` to build your own signed copy. The version
lives in `bouncer/__init__.py`.

## License

MIT — see [LICENSE](LICENSE). Logic Pro is a trademark of Apple Inc.; this
project is not affiliated with Apple.
