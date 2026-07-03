"""Launch BouncerUI with fake tracks so the layout can be inspected
without Logic Pro running."""
import sys
import time

sys.path.insert(0, str(__import__("pathlib").Path(__file__).resolve().parent.parent))
from bouncer.ui import BouncerUI


def loader(post_status):
    post_status("Reading tracks…")
    time.sleep(0.8)
    names = [
        ("Kick", "track"), ("Snare", "track"), ("Hats", "track"),
        ("DRUMS", "folder"), ("Bass", "track"), ("Lead Vox", "track"),
        ("Adlib 1", "track"), ("Adlib 1", "track"), ("Synth Pad.01_04", "track"),
        ("Gtr DI_bip", "track"), ("Reverb Bus", "aux"), ("Stereo Out", "aux"),
    ]
    tracks = [
        {"number": i, "name": n, "kind": k, "position": i - 1, "layout_item": None}
        for i, (n, k) in enumerate(names, 1)
    ]
    return tracks, None


BouncerUI(loader_fn=loader, bounce_fn=None)
