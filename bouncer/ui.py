"""
bouncer/ui.py
Tkinter UI — track checklist, naming options, drag-to-reorder.
Knows nothing about Logic or AX directly.
Returns a result dict or None (cancelled).
"""

import os
import re
import subprocess
import threading
import tkinter as tk
import tkinter.font as tkfont
from tkinter import ttk, messagebox, filedialog

from .bounce import build_filename
from .logic import get_project_bounces_folder, get_folder_states


def _round_rect(canvas, x1, y1, x2, y2, r, **kw):
    """Draw a rounded rectangle as a smoothed polygon."""
    pts = [
        x1 + r, y1,  x2 - r, y1,  x2, y1,  x2, y1 + r,
        x2, y2 - r,  x2, y2,  x2 - r, y2,  x1 + r, y2,
        x1, y2,  x1, y2 - r,  x1, y1 + r,  x1, y1,
    ]
    return canvas.create_polygon(pts, smooth=True, **kw)


class RoundButton(tk.Canvas):
    """Flat rounded button drawn on a Canvas.

    Native tk.Buttons cannot be themed on macOS (they render as white aqua
    chips) and clash with the dark palette. Supports config(state=..., text=...)
    so it can stand in for tk.Button in the load-gating and bounce-run code.
    kind: "primary" (accent fill) or "secondary" (card fill + hairline border).
    """

    def __init__(self, parent, text="", command=None, kind="secondary",
                 ui=None, font=None, padx=14, pady=6, state="normal"):
        self._ui      = ui
        self._command = command
        self._kind    = kind
        self._state   = state
        self._text    = text
        self._font    = font or ui.f_small
        self._padx    = padx
        self._pady    = pady
        self._w_ = self._h_ = 0
        super().__init__(parent, bg=parent.cget("bg"),
                         highlightthickness=0, bd=0, cursor="pointinghand")
        self._draw(hover=False)
        self.bind("<Enter>", lambda e: self._state == "normal" and self._draw(True))
        self.bind("<Leave>", lambda e: self._draw(False))
        self.bind("<Button-1>", self._on_click)

    def _draw(self, hover):
        f = tkfont.Font(font=self._font)
        w = f.measure(self._text) + 2 * self._padx
        h = f.metrics("linespace") + 2 * self._pady
        if (w, h) != (self._w_, self._h_):
            self._w_, self._h_ = w, h
            super().configure(width=w, height=h)
        self.delete("all")
        ui = self._ui
        disabled = self._state == "disabled"
        if self._kind == "primary":
            fill = ui.c_panel if disabled else (
                ui.c_accent_hi if hover else ui.c_accent)
            outline = fill
            fg = ui.c_muted if disabled else "#ffffff"
        else:
            fill = ui.c_hover if (hover and not disabled) else ui.c_panel
            outline = ui.c_border
            fg = ui.c_muted if disabled else ui.c_text
        _round_rect(self, 1, 1, w - 2, h - 2, 9, fill=fill, outline=outline)
        self.create_text(w // 2, h // 2, text=self._text,
                         font=self._font, fill=fg)

    def _on_click(self, _event):
        if self._state != "disabled" and self._command:
            self._command()

    def configure(self, cnf=None, **kw):
        if cnf:
            kw.update(cnf)
        redraw = False
        if "state" in kw:
            self._state = kw.pop("state")
            redraw = True
        if "text" in kw:
            self._text = kw.pop("text")
            redraw = True
        if "command" in kw:
            self._command = kw.pop("command")
        if kw:
            super().configure(**kw)
        if redraw:
            self._draw(False)

    config = configure


class CardRow(tk.Canvas):
    """Rounded card background for a track row.

    Tk frames can't have rounded corners, so the card is a rounded rect on a
    canvas hosting a content frame. The frame is inset horizontally by the
    corner radius so its square corners never cover the canvas rounding.
    """

    RADIUS = 9

    def __init__(self, parent, ui, **kw):
        self._ui = ui
        self._bg = ui.c_panel
        super().__init__(parent, bg=parent.cget("bg"),
                         highlightthickness=0, bd=0, height=10, **kw)
        self.content = tk.Frame(self, bg=self._bg)
        self._win = self.create_window(self.RADIUS, 0, window=self.content,
                                       anchor="nw")
        self.content.bind("<Configure>", self._fit)
        self.bind("<Configure>", self._redraw)

    def _fit(self, _event=None):
        h = self.content.winfo_reqheight()
        if int(self["height"]) != h:
            self.configure(height=h)
        self._redraw()

    def _redraw(self, _event=None):
        w = self.winfo_width()
        h = self.content.winfo_reqheight()
        r = self.RADIUS
        self.delete("bg")
        _round_rect(self, 0, 0, max(w - 1, 2 * r), max(h - 1, 2 * r), r,
                    fill=self._bg, outline=self._bg, tags="bg")
        self.tag_lower("bg")
        self.itemconfigure(self._win, width=max(w - 2 * r, 1))

    def set_bg(self, color):
        """Recolor the card and everything on it (hover highlight)."""
        self._bg = color
        self.itemconfigure("bg", fill=color, outline=color)

        def paint(widget):
            if not isinstance(widget, tk.Entry):
                try:
                    widget.configure(bg=color)
                except tk.TclError:
                    pass
            for child in widget.winfo_children():
                paint(child)
        paint(self.content)


class SlimScrollbar(tk.Canvas):
    """macOS-style scrollbar: slim rounded thumb, no arrows, no trough.
    Drop-in for ttk.Scrollbar's set()/command protocol."""

    def __init__(self, parent, ui, command=None, width=10):
        self._ui      = ui
        self._command = command
        self._first, self._last = 0.0, 1.0
        self._drag = None
        super().__init__(parent, width=width, bg=parent.cget("bg"),
                         highlightthickness=0, bd=0)
        self.bind("<Configure>", lambda e: self._redraw())
        self.bind("<Button-1>", self._on_press)
        self.bind("<B1-Motion>", self._on_drag)
        self.bind("<ButtonRelease-1>",
                  lambda e: setattr(self, "_drag", None))

    def set(self, first, last):
        self._first, self._last = float(first), float(last)
        self._redraw()

    def _thumb(self):
        h = self.winfo_height()
        span = self._last - self._first
        if span >= 1.0 or span <= 0.0 or h <= 0:
            return None
        size = max(int(h * span), 26)
        y = int(self._first / max(1.0 - span, 1e-6) * (h - size))
        return y, y + size

    def _redraw(self):
        self.delete("all")
        thumb = self._thumb()
        if thumb is None:
            return
        y1, y2 = thumb
        w = self.winfo_width()
        r = max((w - 4) // 2, 2)
        _round_rect(self, 2, y1 + 2, w - 2, y2 - 2, r,
                    fill=self._ui.c_scroll, outline=self._ui.c_scroll)

    def _on_press(self, event):
        thumb = self._thumb()
        if thumb is None:
            return
        y1, y2 = thumb
        if y1 <= event.y <= y2:
            self._drag = (event.y, self._first)
        else:
            span = self._last - self._first
            self._moveto(event.y / max(self.winfo_height(), 1) - span / 2)

    def _on_drag(self, event):
        if self._drag is None:
            return
        y0, first0 = self._drag
        self._moveto(first0 + (event.y - y0) / max(self.winfo_height(), 1))

    def _moveto(self, frac):
        span = self._last - self._first
        frac = max(0.0, min(frac, 1.0 - span))
        if self._command:
            self._command("moveto", frac)


class BouncerUI:
    """
    Single-window UI that starts in a loading state and transitions in-place
    once tracks are available.

    loader_fn(post_status) → (tracks, app)
        Called on a background thread. Calls post_status(text) to update the
        status label, returns (tracks, app) on success, or raises RuntimeError
        with a user-readable message on failure.

    bounce_fn(cfg, stop_event) → (completed, errors)
        Called on a background thread when the user clicks Start. cfg["app"]
        carries the AX app reference so bounce_fn needs no closure over it.
    """

    # Choices offered in the Bounce Settings dialog. The strings must match
    # Logic's bounce-dialog popup values — bounce.py matches them via AX.
    KEEP = "Keep current"
    BOUNCE_SETTINGS = [
        ("File Type",   "file_type",   ["WAVE", "AIFF", "CAF"]),
        ("Bit Depth",   "bit_depth",   ["16-bit", "24-bit", "32-bit Float"]),
        ("Sample Rate", "sample_rate", ["44.1 kHz", "48 kHz", "88.2 kHz",
                                        "96 kHz", "176.4 kHz", "192 kHz"]),
        ("Mode",        "mode",        ["Offline", "Realtime"]),
        ("Normalize",   "normalize",   ["Off", "Overload Protection Only", "On"]),
        ("Include Audio Tail",        "audio_tail", ["On", "Off"]),
        ("Include Tempo Information", "tempo_info", ["On", "Off"]),
    ]

    def __init__(self, loader_fn, bounce_fn=None):
        self._loader_fn = loader_fn
        self._bounce_fn = bounce_fn
        self._app        = None
        self.all_tracks  = []
        self.stop_event  = threading.Event()
        self.result      = None
        self._drag_row   = None
        self._drag_y     = 0
        self.rows        = []
        self._bounce_settings = {}

        self.root = tk.Tk()
        self.root.title("Logic Bouncer")
        self.root.resizable(True, True)
        self._init_style()
        self._build_ui()

        self.root.update_idletasks()
        sw = self.root.winfo_screenwidth()
        sh = self.root.winfo_screenheight()
        w = 500
        # Prefer a taller window when the screen has room for it
        h = max(680, min(800, sh - 140))
        self.root.geometry(f"{w}x{h}+{(sw - w) // 2}+{(sh - h) // 2}")
        self.root.minsize(500, 520)

        # Kick off background loading before entering the mainloop so the
        # spinner starts animating as soon as the window first appears.
        self._start_loading()
        self._start_update_check()
        self.root.mainloop()

    # ── Style ────────────────────────────────────────────────────────────────

    def _init_style(self):
        """Fixed dark palette (pro-audio style), fonts, and ttk styling.
        The window is dark regardless of system appearance — like Logic."""
        root = self.root

        self.c_bg        = "#19191c"  # window
        self.c_card      = "#222226"  # panels (track list, loading pane)
        self.c_panel     = "#2b2b30"  # row cards, secondary buttons
        self.c_hover     = "#35353b"  # hovered rows/buttons
        self.c_field     = "#26262b"  # entry fields
        self.c_border    = "#3a3a41"  # hairline borders
        self.c_scroll    = "#4b4b53"  # scrollbar thumb
        self.c_text      = "#ececf1"
        self.c_muted     = "#a0a0a8"
        self.c_accent    = "#3d7bfd"
        self.c_accent_hi = "#5a90ff"
        self.c_error     = "#e5594f"

        family = tkfont.nametofont("TkDefaultFont").actual("family")
        self.f_title   = (family, 17, "bold")
        self.f_body    = (family, 13)
        self.f_bold    = (family, 13, "bold")
        self.f_small   = (family, 11)
        self.f_small_i = (family, 11, "italic")
        self.f_sec     = (family, 11, "bold")
        self.f_btn     = (family, 12)
        self.f_mono    = ("Menlo", 11)

        root.configure(bg=self.c_bg)
        self._dark_titlebar(root)

        # Style the only remaining ttk widget (the loading progressbar) — the
        # aqua theme ignores color options, so switch to clam first.
        # Scrollbars are the custom SlimScrollbar, not ttk.
        try:
            style = ttk.Style(root)
            style.theme_use("clam")
            style.configure(
                "Horizontal.TProgressbar",
                background=self.c_accent, troughcolor=self.c_panel,
                bordercolor=self.c_card,
                lightcolor=self.c_accent, darkcolor=self.c_accent,
            )
        except tk.TclError:
            pass

        # Shared styling for tk.Entry fields
        self._entry_kw = dict(
            bg=self.c_field, fg=self.c_text, insertbackground=self.c_text,
            relief="flat", bd=0, highlightthickness=1,
            highlightbackground=self.c_border, highlightcolor=self.c_accent,
            selectbackground=self.c_accent, selectforeground="#ffffff",
        )

        self._hover_row = None

    def _dark_titlebar(self, window):
        """Force the dark titlebar/native-control appearance on a window so
        it matches the palette even when the system is in light mode."""
        for appearance in ("darkaqua", "darkAqua"):
            try:
                self.root.tk.call("::tk::unsupported::MacWindowStyle",
                                  "appearance", window._w, appearance)
                return
            except tk.TclError:
                continue

    def _section(self, parent, title):
        """A titled section: small muted header over a plain content frame.
        Returns (wrapper, header_label, body_frame); caller packs the wrapper."""
        wrap = tk.Frame(parent, bg=self.c_bg)
        hdr = tk.Label(wrap, text=title, font=self.f_sec,
                       fg=self.c_muted, bg=self.c_bg, anchor="w")
        hdr.pack(fill="x")
        body = tk.Frame(wrap, bg=self.c_bg)
        body.pack(fill="both", expand=True, pady=(3, 0))
        return wrap, hdr, body

    def _paint_row(self, row, bg):
        row["frame"].set_bg(bg)

    def _set_hover(self, row):
        if self._hover_row is row:
            return
        if self._hover_row in self.rows:
            self._paint_row(self._hover_row, self.c_panel)
        self._hover_row = row
        if row is not None:
            self._paint_row(row, self.c_hover)

    # ── Build ────────────────────────────────────────────────────────────────

    def _build_ui(self):
        root = self.root
        self._load_gated = []

        # ── Header (top) ─────────────────────────────────────────────────────
        header = tk.Frame(root, bg=self.c_bg)
        header.pack(fill="x", padx=16, pady=(14, 4))
        tk.Label(header, text="Logic Bouncer", font=self.f_title,
                 fg=self.c_text, bg=self.c_bg).pack(fill="x")
        tk.Label(header,
                 text="Check tracks to bounce — drag to reorder, double-click to rename",
                 fg=self.c_muted, bg=self.c_bg,
                 font=self.f_small).pack(fill="x")
        # Shown only when the update check finds a newer release.
        self._update_label = tk.Label(header, text="", fg=self.c_accent_hi,
                                      bg=self.c_bg, font=self.f_small,
                                      cursor="pointinghand")

        # ── Pack order determines resize priority.  Fixed sections are packed
        #    with side="bottom" first (bottommost first) so Tkinter reserves
        #    their space before allocating anything to the flexible track list.
        #    The track list is packed last with expand=True and absorbs all
        #    remaining vertical space.

        # 1. Action buttons — very bottom, primary button on the right
        bf = tk.Frame(root, bg=self.c_bg)
        bf.pack(side="bottom", fill="x", padx=16, pady=(4, 14))
        self._start_btn = RoundButton(bf, text="Start Bouncing", kind="primary",
                                      ui=self, font=self.f_body, padx=18, pady=7,
                                      command=self._confirm, state="disabled")
        self._start_btn.pack(side="right")
        self._load_gated.append(self._start_btn)
        self._cancel_btn = RoundButton(bf, text="Cancel", ui=self,
                                       font=self.f_body, padx=16, pady=7,
                                       command=self.root.destroy)
        self._cancel_btn.pack(side="right", padx=(0, 8))
        self._stop_btn = RoundButton(bf, text="Stop", kind="primary", ui=self,
                                     font=self.f_body, padx=18, pady=7,
                                     command=self._request_stop)
        # _stop_btn starts unpacked; swapped in during a bounce run
        self._settings_btn = RoundButton(bf, text="Bounce Settings…", ui=self,
                                         font=self.f_body, padx=14, pady=7,
                                         command=self._show_bounce_settings)
        self._settings_btn.pack(side="right", padx=(0, 8))

        root.bind("<Return>", lambda e: self._confirm())
        # Esc deliberately does NOT quit the app; it only cancels an
        # in-progress name edit (bound on the entry itself).
        root.bind("<Button-1>", self._click_outside_edit, add="+")

        # 2. Naming + Output Folder — fixed height, above action buttons
        bottom_fixed = tk.Frame(root, bg=self.c_bg)
        bottom_fixed.pack(side="bottom", fill="x", padx=16, pady=(0, 2))

        # Naming
        nf_wrap, _, nf = self._section(bottom_fixed, "Naming")
        nf_wrap.pack(fill="x", pady=(6, 8))
        nf.columnconfigure(1, weight=1)
        nf.columnconfigure(3, weight=1)

        self.vars = {}
        fields = [
            ("Prefix", "prefix", ""),
            ("Suffix", "suffix", ""),
            ("Start #", "start", "1"),
            ("Padding", "padding", "2"),
        ]
        for i, (lbl, key, default) in enumerate(fields):
            col = (i % 2) * 2
            row = i // 2
            tk.Label(nf, text=lbl, anchor="e", font=self.f_small,
                     fg=self.c_muted, bg=self.c_bg).grid(
                row=row, column=col, sticky="e", pady=2, padx=(0, 4)
            )
            v = tk.StringVar(value=default)
            self.vars[key] = v
            tk.Entry(nf, textvariable=v, width=10, font=self.f_body,
                     **self._entry_kw).grid(
                row=row, column=col + 1, sticky="ew", pady=3, padx=(0, 10),
                ipady=3,
            )

        self.number_first = tk.BooleanVar(value=True)
        tk.Checkbutton(
            nf, text="Number before prefix",
            variable=self.number_first, font=self.f_small,
            fg=self.c_text, bg=self.c_bg,
            command=self._update_preview,
        ).grid(row=2, column=0, columnspan=2, sticky="w", pady=(3, 0))

        self.deduplicate_names = tk.BooleanVar(value=True)
        tk.Checkbutton(
            nf, text="Deduplicate names",
            variable=self.deduplicate_names, font=self.f_small,
            fg=self.c_text, bg=self.c_bg,
        ).grid(row=2, column=2, columnspan=2, sticky="w", pady=(3, 0))

        self.preview = tk.Label(
            nf, text="", fg=self.c_accent, bg=self.c_bg,
            font=self.f_mono, anchor="w",
        )
        self.preview.grid(row=3, column=0, columnspan=4, sticky="w", pady=(2, 0))

        for v in self.vars.values():
            v.trace_add("write", lambda *_: self._update_preview())
        self._update_preview()

        # Output folder
        of_wrap, _, of = self._section(bottom_fixed, "Output Folder")
        of_wrap.pack(fill="x")

        folder_row = tk.Frame(of, bg=self.c_bg)
        folder_row.pack(fill="x")

        self.output_folder   = tk.StringVar(value="")
        self._folder_display = tk.StringVar(value="Default (Logic's last used folder)")

        def _browse():
            initial = (
                get_project_bounces_folder(self._app)
                if self._app is not None
                else None
            ) or os.path.expanduser("~")
            path = filedialog.askdirectory(title="Choose output folder", initialdir=initial)
            if path:
                self.output_folder.set(path)
                self._folder_display.set(path)
                folder_label.config(fg=self.c_text)

        RoundButton(folder_row, text="Browse…", command=_browse,
                    ui=self, padx=11, pady=4).pack(side="right")

        folder_label = tk.Label(
            folder_row,
            textvariable=self._folder_display,
            fg=self.c_muted, bg=self.c_bg, font=self.f_mono, anchor="w",
        )
        folder_label.pack(side="left", fill="x", expand=True)
        folder_label.bind(
            "<Configure>",
            lambda e: _truncate_label(folder_label, self._folder_display.get()),
        )

        def _truncate_label(lbl, full_text):
            lbl.update_idletasks()
            avail = lbl.winfo_width()
            if avail <= 1:
                return
            font = tkfont.Font(font=lbl.cget("font"))
            if font.measure(full_text) <= avail:
                lbl.config(text=full_text)
                return
            ellipsis = "…"
            trimmed = full_text
            while trimmed and font.measure(ellipsis + trimmed) > avail:
                trimmed = trimmed[1:]
            lbl.config(text=ellipsis + trimmed)

        self._folder_display.trace_add(
            "write",
            lambda *_: _truncate_label(folder_label, self._folder_display.get()),
        )

        # 3. Filter button rows (top, fixed, centered)
        # Row 1: selection filters (load-gated)
        fb1_outer = tk.Frame(root, bg=self.c_bg)
        fb1_outer.pack(fill="x", padx=14, pady=(6, 0))
        fb1 = tk.Frame(fb1_outer, bg=self.c_bg)
        fb1.pack()  # no fill → centred within the window
        for txt, cmd in [
            ("All",               lambda: [r["var"].set(True)  for r in self.rows]),
            ("None",              lambda: [r["var"].set(False) for r in self.rows]),
            ("Child tracks only", self._select_children_only),
            ("Smart select",      self._smart_select),
        ]:
            btn = RoundButton(fb1, text=txt, command=cmd, ui=self,
                              font=self.f_btn, padx=14, pady=5,
                              state="disabled")
            btn.pack(side="left", padx=3, pady=2)
            self._load_gated.append(btn)

        # Row 2: project/utility buttons
        fb2_outer = tk.Frame(root, bg=self.c_bg)
        fb2_outer.pack(fill="x", padx=14, pady=(0, 2))
        fb2 = tk.Frame(fb2_outer, bg=self.c_bg)
        fb2.pack()  # no fill → centred within the window
        self._load_project_btn = RoundButton(fb2, text="Load Project",
                                             command=self._launch_logic,
                                             ui=self, font=self.f_btn,
                                             padx=14, pady=5)
        self._load_project_btn.pack(side="left", padx=3, pady=2)
        self._reload_btn = RoundButton(fb2, text="Reload", command=self._retry,
                                       ui=self, font=self.f_btn,
                                       padx=14, pady=5)
        # _reload_btn NOT packed until _on_load_success()
        self._clean_btn = RoundButton(fb2, text="Clean names",
                                      command=self._clean_names,
                                      ui=self, font=self.f_btn,
                                      padx=14, pady=5, state="disabled")
        # _clean_btn NOT packed until _on_load_success() so it sits right of Reload
        self._load_gated.append(self._clean_btn)

        # 4. Track list — flexible, fills all remaining space between top and bottom
        tf_wrap = tk.Frame(root, bg=self.c_bg)
        tf_wrap.pack(fill="both", expand=True, padx=16, pady=(4, 4))
        self._tracks_header = tk.Label(tf_wrap, text="Tracks", font=self.f_sec,
                                       fg=self.c_muted, bg=self.c_bg, anchor="w")
        self._tracks_header.pack(fill="x")
        lf = tk.Frame(tf_wrap, bg=self.c_card, highlightthickness=1,
                      highlightbackground=self.c_border)
        lf.pack(fill="both", expand=True, pady=(3, 0))

        # ── Loading / error pane ─────────────────────────────────────────────
        # Visible until _on_load_success(); hidden and replaced by the canvas.
        self._load_pane = tk.Frame(lf, bg=self.c_card)
        self._load_pane.pack(fill="both", expand=True)

        # pack(expand=True) without fill centres _center in its parent
        _center = tk.Frame(self._load_pane, bg=self.c_card)
        _center.pack(expand=True)

        self._load_status_var = tk.StringVar(value="Connecting to Logic Pro…")
        self._load_status_lbl = tk.Label(
            _center, textvariable=self._load_status_var,
            font=self.f_body, fg=self.c_muted, bg=self.c_card,
            wraplength=400, justify="center",
        )
        self._load_status_lbl.pack()

        self._load_bar = ttk.Progressbar(_center, mode="indeterminate", length=240)
        self._load_bar.pack(pady=(8, 0))

        # Retry / Launch buttons live here but are not packed until _on_load_error()
        self._retry_btn = RoundButton(_center, text="Retry", ui=self,
                                      font=self.f_body, padx=24, pady=6,
                                      command=self._retry)
        self._launch_btn = RoundButton(_center, text="Launch Logic Pro", ui=self,
                                       font=self.f_body, padx=18, pady=6,
                                       command=self._launch_logic)

        # ── Track canvas / scrollbar ─────────────────────────────────────────
        # Created now for early event-binding; NOT packed until _on_load_success().
        self._track_canvas = tk.Canvas(lf, borderwidth=0, highlightthickness=0,
                                       bg=self.c_card)
        self._track_sb = SlimScrollbar(lf, ui=self,
                                       command=self._track_canvas.yview)
        self.inner = tk.Frame(self._track_canvas, bg=self.c_card)
        self.inner.bind(
            "<Configure>",
            lambda e: self._track_canvas.configure(
                scrollregion=self._track_canvas.bbox("all")
            ),
        )
        self._canvas_win = self._track_canvas.create_window(
            (0, 0), window=self.inner, anchor="nw"
        )
        self._track_canvas.configure(yscrollcommand=self._track_sb.set)
        self._track_canvas.bind(
            "<Configure>",
            lambda e: self._track_canvas.itemconfig(
                self._canvas_win, width=e.width
            ),
        )
        self._track_canvas.bind(
            "<MouseWheel>",
            lambda e: self._track_canvas.yview_scroll(-(e.delta // 120), "units"),
        )
        self._track_canvas.bind("<Leave>", lambda e: self._set_hover(None))

        self.rows = []


    # ── Loading state ────────────────────────────────────────────────────────

    def _start_loading(self) -> None:
        """Start the spinner and kick off the background load thread."""
        self._load_bar.start(12)

        def _run():
            try:
                tracks, app = self._loader_fn(
                    lambda txt: self.root.after(0, lambda: self.set_load_status(txt))
                )
                self.root.after(0, lambda: self._on_load_success(tracks, app))
            except Exception as e:
                msg = str(e)
                self.root.after(0, lambda: self._on_load_error(msg))

        threading.Thread(target=_run, daemon=True).start()

    def _start_update_check(self) -> None:
        """Ask GitHub for a newer release in the background; show a link if so."""
        def _run():
            from .updates import check_for_update
            found = check_for_update()
            if found:
                self.root.after(0, lambda: self._show_update(*found))

        threading.Thread(target=_run, daemon=True).start()

    def _show_update(self, version: str, url: str) -> None:
        self._update_label.configure(
            text=f"Logic Bouncer {version} is available — click to download")
        self._update_label.bind(
            "<Button-1>", lambda e: subprocess.Popen(["open", url]))
        self._update_label.pack(fill="x", pady=(4, 0))

    def set_load_status(self, text: str) -> None:
        """Update the status label from the background thread via root.after()."""
        self._load_status_var.set(text)

    def _on_load_success(self, tracks: list, app) -> None:
        """
        Called on the main thread once the loader succeeds.
        Hides the loading pane, populates the track list in-place, enables controls.
        """
        self.all_tracks = tracks
        self._app = app

        # Swap loading pane out, track canvas in
        self._load_bar.stop()
        self._load_pane.pack_forget()
        self._track_sb.pack(side="right", fill="y")
        self._track_canvas.pack(side="left", fill="both", expand=True)

        for t in tracks:
            self._add_row(t)

        for w in self._load_gated:
            w.config(state="normal")

        # Show Reload and Clean names buttons now that tracks are populated
        self._reload_btn.pack(side="left", padx=4, pady=2)
        self._clean_btn.pack(side="left", padx=4, pady=2)

        # Set padding width based on session size.
        total = len(self.rows)
        if total < 10:
            padding = 1
        elif total < 100:
            padding = 2
        elif total < 1000:
            padding = 3
        else:
            padding = 4
        self.vars["padding"].set(str(padding))

        self._update_preview()

        # Apply smart selection as the default once the UI is fully rendered.
        self.root.after(100, self._smart_select)

        # Bring the LogicBouncer window to the front after a short delay so
        # Logic Pro has time to finish its own post-AX operations first.
        self.root.after(1500, lambda: (self.root.lift(), self.root.focus_force()))

    def _on_load_error(self, msg: str) -> None:
        """
        Called on the main thread when the loader raises.
        Replaces the spinner with a red error message, a Retry button, and a
        Launch Logic Pro button.
        """
        self._load_bar.stop()
        self._load_bar.pack_forget()
        self._load_status_lbl.config(fg=self.c_error)
        self._load_status_var.set(msg)
        self._retry_btn.pack(pady=(12, 0))
        self._launch_btn.pack(pady=(6, 0))

    def _retry(self) -> None:
        """Reset to loading state and re-run the loader. Also serves as Reload."""
        # Discard any rows from a partial previous attempt
        for r in self.rows:
            r["frame"].destroy()
        self.rows.clear()
        self._hover_row = None
        self._app = None
        self.all_tracks = []

        # If a previous success had shown the canvas, hide it again
        self._track_canvas.pack_forget()
        self._track_sb.pack_forget()

        # Disable controls again
        for w in self._load_gated:
            w.config(state="disabled")

        # Reset loading pane to initial state
        self._retry_btn.pack_forget()
        self._launch_btn.pack_forget()
        self._reload_btn.pack_forget()
        self._clean_btn.pack_forget()
        self._load_status_lbl.config(fg=self.c_muted)
        self._load_status_var.set("Connecting to Logic Pro…")
        self._load_bar.pack(pady=(8, 0))

        if not self._load_pane.winfo_ismapped():
            self._load_pane.pack(fill="both", expand=True)

        self._start_loading()

    def _launch_logic(self) -> None:
        """Launch Logic Pro and poll until a project with tracks is found."""
        subprocess.run(["open", "-a", "Logic Pro"], capture_output=True)
        # Reset to a clean polling state
        self._launch_btn.pack_forget()
        self._retry_btn.pack_forget()
        self._load_status_lbl.config(fg=self.c_muted)
        self._load_bar.pack(pady=(8, 0))
        self._load_bar.start(12)
        self.set_load_status("Waiting for Logic Pro to open…")
        self._poll_for_logic(30)  # 30 × 2 s ≈ 60 s timeout

    def _poll_for_logic(self, attempts_remaining: int) -> None:
        """
        Try the loader once in a background thread. On failure, reschedule
        after 2 s until attempts_remaining reaches zero, then show an error.
        Status updates from the loader are suppressed during polling so the
        "Waiting…" message stays visible the whole time.
        """
        def _run():
            try:
                tracks, app = self._loader_fn(lambda txt: None)
                self.root.after(0, lambda: self._on_load_success(tracks, app))
            except Exception:
                if attempts_remaining > 1:
                    self.root.after(2000,
                                    lambda: self._poll_for_logic(attempts_remaining - 1))
                else:
                    self.root.after(0, lambda: self._on_load_error(
                        "No project detected after 60 seconds.\n\n"
                        "Please open a project in Logic Pro."
                    ))

        threading.Thread(target=_run, daemon=True).start()

    # ── Track rows ───────────────────────────────────────────────────────────

    def _select_children_only(self):
        for r in self.rows:
            r["var"].set(r["track"].get("kind", "track") == "track")

    def _smart_select(self):
        """
        Select tracks according to the live folder state in Logic.

        Collapsed folder children are INVISIBLE in the AX tree, so every
        visible track is either the folder header itself, a sibling of a
        folder, or a child of an EXPANDED folder.  A track is a child of a
        folder only when:
          1. That folder is expanded, AND
          2. The track's number is consecutive with the previous visible
             track's number (no gap).  A gap means the next track is a
             sibling at the same nesting level, not a child.

        Selection rules:
          - Collapsed folder  → selected (represents its hidden children)
          - Expanded folder   → deselected
          - Consecutive track after an expanded folder (child) → selected
          - Track after a number gap (sibling/standalone) → selected if kind=="track"
          - aux → deselected
        """
        if self._app is None:
            return

        try:
            folder_states = get_folder_states(self._app)
        except Exception:
            return

        # Walk visible tracks in track-number order to assign each non-folder
        # track to a parent folder (or None for siblings/standalones).
        # A non-folder track inherits the current folder context only while
        # track numbers remain strictly consecutive; any gap resets the context.
        sorted_rows = sorted(self.rows, key=lambda r: r["track"]["number"])
        parent_of: dict[int, int | None] = {}
        current_folder: int | None = None
        prev_num: int | None = None

        for r in sorted_rows:
            num  = r["track"]["number"]
            kind = r["track"].get("kind", "track")
            if kind == "folder":
                current_folder = num
            else:
                if current_folder is not None and prev_num is not None and num == prev_num + 1:
                    parent_of[num] = current_folder
                else:
                    # Gap or no preceding folder → sibling/standalone
                    current_folder = None
                    parent_of[num] = None
            prev_num = num

        for r in self.rows:
            num  = r["track"]["number"]
            kind = r["track"].get("kind", "track")

            if kind == "folder":
                state = folder_states.get(num, "expanded")
                r["var"].set(state == "collapsed")

            elif kind == "track":
                pfn = parent_of.get(num)
                if pfn is None:
                    r["var"].set(True)  # sibling or standalone
                else:
                    state = folder_states.get(pfn, "expanded")
                    r["var"].set(state == "expanded")

            else:  # aux
                r["var"].set(False)

    # ── Bounce settings ──────────────────────────────────────────────────────

    def _show_bounce_settings(self):
        """Dialog for Logic's bounce-dialog options. 'Keep current' (the
        default) means the option is left exactly as Logic last used it."""
        dlg = tk.Toplevel(self.root)
        dlg.withdraw()
        dlg.title("Bounce Settings")
        dlg.configure(bg=self.c_bg)
        dlg.transient(self.root)
        dlg.resizable(False, False)
        self._dark_titlebar(dlg)
        dlg.bind("<Escape>", lambda e: dlg.destroy())

        tk.Label(
            dlg,
            text="Applied in Logic's bounce dialog before each bounce.\n"
                 "“Keep current” leaves Logic's last-used value untouched.",
            font=self.f_small, fg=self.c_muted, bg=self.c_bg, justify="left",
        ).grid(row=0, column=0, columnspan=2, sticky="w",
               padx=16, pady=(14, 10))

        settings_vars = {}
        for i, (label, key, choices) in enumerate(self.BOUNCE_SETTINGS, start=1):
            tk.Label(dlg, text=label, font=self.f_small, fg=self.c_muted,
                     bg=self.c_bg, anchor="e").grid(
                row=i, column=0, sticky="e", padx=(16, 8), pady=3)
            v = tk.StringVar(value=self._bounce_settings.get(key, self.KEEP))
            settings_vars[key] = v
            tk.OptionMenu(dlg, v, self.KEEP, *choices).grid(
                row=i, column=1, sticky="ew", padx=(0, 16), pady=3)
        dlg.columnconfigure(1, weight=1)

        def _save():
            self._bounce_settings = {
                k: v.get() for k, v in settings_vars.items()
                if v.get() != self.KEEP
            }
            dlg.destroy()

        bf = tk.Frame(dlg, bg=self.c_bg)
        bf.grid(row=len(self.BOUNCE_SETTINGS) + 1, column=0, columnspan=2,
                pady=(12, 14))
        RoundButton(bf, text="Cancel", ui=self, font=self.f_body,
                    padx=16, pady=6, command=dlg.destroy).pack(
            side="left", padx=4)
        RoundButton(bf, text="Save", kind="primary", ui=self, font=self.f_body,
                    padx=20, pady=6, command=_save).pack(side="left", padx=4)

        dlg.update_idletasks()
        w, h = dlg.winfo_reqwidth(), dlg.winfo_reqheight()
        sw, sh = dlg.winfo_screenwidth(), dlg.winfo_screenheight()
        dlg.geometry(f"+{(sw - w) // 2}+{(sh - h) // 2}")
        dlg.deiconify()
        dlg.grab_set()

    # ── Clean names ──────────────────────────────────────────────────────────

    @staticmethod
    def _clean_name(name: str) -> str:
        """Strip DAW-generated suffixes; keep bare single digits, remove zero-padded ones."""
        patterns = [
            re.compile(r'\.\d{2,}_\d{2,}$'),                    # .01_04, .01_01
            re.compile(r'[._](cm|bip|wav|aiff?)$', re.IGNORECASE), # .cm _cm .bip _bip .wav .aif .aiff
            re.compile(r'\.0\d+$'),                              # .01, .001
            re.compile(r' 0\d+$'),                               # " 01", " 001"
        ]
        prev = None
        while prev != name:
            prev = name
            for pat in patterns:
                name = pat.sub('', name)
        return name.strip()

    def _clean_names(self):
        changes = [
            (row, self._clean_name(row["track"]["name"]))
            for row in self.rows
            if not row["custom_name"]
            and self._clean_name(row["track"]["name"]) != row["track"]["name"]
            and self._clean_name(row["track"]["name"])
        ]
        if not changes:
            messagebox.showinfo("Clean Names", "No names need cleaning.")
            return
        self._show_clean_preview(changes)

    def _show_clean_preview(self, changes: list):
        dlg = tk.Toplevel(self.root)
        dlg.withdraw()
        dlg.title("Clean Names — Preview")
        dlg.resizable(True, True)
        dlg.transient(self.root)
        dlg.minsize(400, 300)
        dlg.configure(bg=self.c_bg)
        self._dark_titlebar(dlg)
        dlg.bind("<Escape>", lambda e: dlg.destroy())

        # Header — packed first so it sits at the top
        tk.Label(
            dlg,
            text=f"{len(changes)} name(s) will be updated:",
            font=self.f_bold, fg=self.c_text, bg=self.c_bg,
        ).pack(pady=(12, 4), padx=12, anchor="w")

        # Buttons — packed with side="bottom" BEFORE the list so Tkinter
        # reserves their space first; the list then fills the remainder.
        bf = tk.Frame(dlg, bg=self.c_bg)
        bf.pack(side="bottom", pady=(0, 12))
        RoundButton(bf, text="Cancel", ui=self, font=self.f_body,
                    padx=16, pady=6, command=dlg.destroy).pack(side="left", padx=4)
        RoundButton(
            bf, text="Apply", kind="primary", ui=self, font=self.f_body,
            padx=20, pady=6,
            command=lambda: self._apply_clean(changes, dlg),
        ).pack(side="left", padx=4)

        # Scrollable preview list — fills remaining space above the buttons
        list_frame = tk.Frame(dlg, bg=self.c_card, highlightthickness=1,
                              highlightbackground=self.c_border)
        list_frame.pack(fill="both", expand=True, padx=12, pady=(0, 10))
        canvas = tk.Canvas(list_frame, borderwidth=0, highlightthickness=0,
                           bg=self.c_card)
        sb = SlimScrollbar(list_frame, ui=self, command=canvas.yview)
        inner = tk.Frame(canvas, bg=self.c_card)
        inner.bind("<Configure>", lambda e: canvas.configure(scrollregion=canvas.bbox("all")))
        canvas.create_window((0, 0), window=inner, anchor="nw")
        canvas.configure(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y")
        canvas.pack(side="left", fill="both", expand=True)

        for _row, cleaned in changes:
            original = _row["track"]["name"]
            line = tk.Frame(inner, bg=self.c_card)
            line.pack(fill="x", pady=1, padx=8)
            tk.Label(line, text=original, fg=self.c_muted, bg=self.c_card,
                     anchor="w").pack(side="left")
            tk.Label(line, text=" → ", fg=self.c_muted,
                     bg=self.c_card).pack(side="left")
            tk.Label(line, text=cleaned, anchor="w", fg=self.c_text,
                     bg=self.c_card, font=self.f_bold).pack(side="left")

        # Bind scroll on the canvas and every widget inside it so events that
        # land on labels are forwarded to the canvas rather than ignored.
        scroll_fn = lambda e: canvas.yview_scroll(-(e.delta // 120), "units")
        canvas.bind("<MouseWheel>", scroll_fn)

        def _bind_scroll(widget):
            widget.bind("<MouseWheel>", scroll_fn)
            for child in widget.winfo_children():
                _bind_scroll(child)
        _bind_scroll(inner)

        dlg.update_idletasks()
        w = 460
        h = min(420, 80 + len(changes) * 22 + 60)
        sw, sh = dlg.winfo_screenwidth(), dlg.winfo_screenheight()
        dlg.geometry(f"{w}x{h}+{(sw - w) // 2}+{(sh - h) // 2}")
        dlg.deiconify()
        dlg.grab_set()

    def _apply_clean(self, changes: list, dlg: tk.Toplevel):
        dlg.destroy()
        for row, cleaned in changes:
            original = row["track"]["name"]
            row["custom_name"] = cleaned
            row["name_label"].config(text=cleaned)
            if not row["name_label"].winfo_ismapped():
                row["name_label"].pack(side="left")
            row["orig_label"].config(text=f"({original})")
            if not row["orig_label"].winfo_ismapped():
                row["orig_label"].pack(side="left", padx=(4, 0))
        self._update_preview()

    def _add_row(self, track: dict):
        kind  = track.get("kind", "track")
        card = CardRow(self.inner, ui=self, cursor="fleur")
        card.pack(fill="x", padx=8, pady=2)
        frame = card.content
        frame.configure(cursor="fleur")

        var = tk.BooleanVar(value=(kind == "track"))
        var.trace_add("write", lambda *_: self._update_preview())
        tk.Checkbutton(frame, variable=var, bg=self.c_panel).pack(
            side="left", padx=(4, 0), pady=2)

        name_frame = tk.Frame(frame, bg=self.c_panel, cursor="fleur")
        name_frame.pack(side="left", fill="x", expand=True, padx=(4, 0))

        name_label = tk.Label(name_frame, text=track["name"], anchor="w",
                              font=self.f_body, fg=self.c_text,
                              bg=self.c_panel, cursor="fleur")
        name_label.pack(side="left")

        orig_label = tk.Label(
            name_frame, text="", fg=self.c_muted, bg=self.c_panel,
            font=self.f_small_i, anchor="w", cursor="fleur",
        )
        # orig_label and name_entry start unpacked; shown only when relevant
        name_entry = tk.Entry(name_frame, font=self.f_body, **self._entry_kw)

        if kind != "track":
            tk.Label(
                frame,
                text="folder" if kind == "folder" else "aux",
                font=self.f_small_i,
                fg=self.c_muted, bg=self.c_panel,
            ).pack(side="right", padx=8)

        tk.Label(frame, text=f"{track['number']}",
                 fg=self.c_muted, bg=self.c_panel, font=self.f_mono,
                 anchor="e", width=4).pack(side="right", padx=(4, 4), pady=2)

        row = {
            "var": var, "track": track, "frame": card,
            "name_label": name_label, "orig_label": orig_label,
            "name_entry": name_entry, "custom_name": "", "editing": False,
        }
        self.rows.append(row)
        self._bind_drag(card, row)

        for w in [name_frame, name_label, orig_label]:
            w.bind("<Double-Button-1>", lambda e, r=row: self._start_name_edit(r))

        # Bind hover + scroll on the whole row so events landing on labels
        # reach the canvas rather than being ignored
        def _bind_row(widget):
            widget.bind("<Enter>", lambda e: self._set_hover(row), add="+")
            if not isinstance(widget, tk.Entry):
                widget.bind("<MouseWheel>",
                            lambda e: self._track_canvas.yview_scroll(
                                -(e.delta // 120), "units"))
            for child in widget.winfo_children():
                _bind_row(child)
        _bind_row(card)

    # ── Drag-to-reorder ──────────────────────────────────────────────────────

    def _bind_drag(self, widget, row):
        """Recursively bind drag events, skipping Entry widgets."""
        if not isinstance(widget, tk.Entry):
            widget.bind("<ButtonPress-1>",   lambda e, r=row: self._drag_start(e, r))
            widget.bind("<B1-Motion>",       self._drag_motion)
            widget.bind("<ButtonRelease-1>", self._drag_release)
        for child in widget.winfo_children():
            self._bind_drag(child, row)

    def _drag_start(self, event, row):
        self._drag_row = row
        self._drag_y   = event.y_root

    def _drag_motion(self, event):
        if not self._drag_row:
            return
        dy  = event.y_root - self._drag_y
        idx = self.rows.index(self._drag_row)
        if dy < -18 and idx > 0:
            self._swap(idx, idx - 1)
            self._drag_y = event.y_root
        elif dy > 18 and idx < len(self.rows) - 1:
            self._swap(idx, idx + 1)
            self._drag_y = event.y_root

    def _drag_release(self, _event):
        self._drag_row = None

    def _swap(self, i: int, j: int):
        self.rows[i], self.rows[j] = self.rows[j], self.rows[i]
        for r in self.rows:
            r["frame"].pack_forget()
        for r in self.rows:
            r["frame"].pack(fill="x", padx=8, pady=2)

    # ── Inline name editing ──────────────────────────────────────────────────

    def _start_name_edit(self, row):
        if row["editing"]:
            return
        row["editing"] = True
        entry = row["name_entry"]
        row["name_label"].pack_forget()
        if row["custom_name"]:
            row["orig_label"].pack_forget()
        entry.delete(0, "end")
        entry.insert(0, row["custom_name"] or row["track"]["name"])
        entry.pack(side="left", fill="x", expand=True)
        entry.select_range(0, "end")
        entry.focus_set()
        entry.bind("<Return>",   lambda e, r=row: (self._commit_name_edit(r), "break")[1])
        entry.bind("<Escape>",   lambda e, r=row: self._cancel_name_edit(r))
        entry.bind("<FocusOut>", lambda e, r=row: self._cancel_name_edit(r))

    def _click_outside_edit(self, event):
        """Clicking anywhere other than the active name entry cancels the
        edit — only Return commits. (Bound on root: clicks on Labels/Canvas
        don't move focus in Tk, so FocusOut alone isn't enough.)"""
        for row in self.rows:
            if not row["editing"]:
                continue
            own = (row["name_entry"], row["name_label"],
                   row["orig_label"], row["name_entry"].master)
            if event.widget not in own:
                self._cancel_name_edit(row)

    def _commit_name_edit(self, row):
        if not row["editing"]:
            return
        row["editing"] = False
        entry    = row["name_entry"]
        value    = entry.get().strip()
        original = row["track"]["name"]
        entry.pack_forget()
        if value and value != original:
            row["custom_name"] = value
            row["name_label"].config(text=value)
            row["name_label"].pack(side="left")
            row["orig_label"].config(text=f"({original})")
            row["orig_label"].pack(side="left", padx=(4, 0))
        else:
            row["custom_name"] = ""
            row["name_label"].config(text=original)
            row["name_label"].pack(side="left")
        self._update_preview()

    def _cancel_name_edit(self, row):
        if not row["editing"]:
            return
        row["editing"] = False
        row["name_entry"].pack_forget()
        row["name_label"].pack(side="left")
        if row["custom_name"]:
            row["orig_label"].pack(side="left", padx=(4, 0))

    # ── Preview / confirm ────────────────────────────────────────────────────

    def _update_preview(self):
        if not getattr(self, "rows", None):
            return
        selected_count = sum(1 for r in self.rows if r["var"].get())
        total_count    = len(self.rows)
        self._tracks_header.config(
            text=f"Tracks — {selected_count} of {total_count} selected")
        try:
            prefix  = self.vars["prefix"].get().strip()
            suffix  = self.vars["suffix"].get().strip()
            start   = int(self.vars["start"].get() or 1)
            padding = int(self.vars["padding"].get() or 2)
            nf      = self.number_first.get()
            name    = next(
                (r["custom_name"] or r["track"]["name"] for r in self.rows if r["var"].get()),
                "TrackName",
            )
            self.preview.config(
                text=build_filename(prefix, suffix, start, padding, name, nf) + ".wav"
            )
        except ValueError:
            self.preview.config(text="(invalid number)")

    def _confirm(self):
        selected_rows = [r for r in self.rows if r["var"].get()]
        selected = [r["track"] for r in selected_rows]
        if not selected:
            messagebox.showwarning("No tracks selected", "Check at least one track.")
            return
        try:
            start   = int(self.vars["start"].get())
            padding = int(self.vars["padding"].get())
        except ValueError:
            messagebox.showerror("Invalid input", "Start and padding must be integers.")
            return

        cfg = {
            "tracks":         selected,
            "custom_names":   [r["custom_name"] for r in selected_rows],
            "prefix":         self.vars["prefix"].get().strip(),
            "suffix":         self.vars["suffix"].get().strip(),
            "start":          start,
            "padding":        padding,
            "number_first":   self.number_first.get(),
            "output_folder":  self.output_folder.get(),
            "app":            self._app,   # passed through so bounce_fn needs no closure
            "all_tracks":     self.all_tracks,  # full visible list for home_to_top sizing
            "deduplicate_names": self.deduplicate_names.get(),
            "bounce_settings":   dict(self._bounce_settings),
        }
        if self._bounce_fn:
            self._begin_bounce(cfg)
        else:
            self.result = cfg
            self.root.destroy()

    def _begin_bounce(self, cfg):
        self.stop_event.clear()
        self._start_btn.pack_forget()
        self._cancel_btn.config(state="disabled")
        self._stop_btn.pack(side="right", before=self._cancel_btn)

        def _run():
            completed, errors = self._bounce_fn(cfg, self.stop_event)
            stopped = self.stop_event.is_set()
            self.root.after(0, lambda: self._on_bounce_done(stopped, completed, errors))

        threading.Thread(target=_run, daemon=True).start()

    def _request_stop(self):
        self.stop_event.set()
        self._stop_btn.config(state="disabled", text="Stopping…")

    def _on_bounce_done(self, stopped: bool, completed: int, errors: list):
        self._stop_btn.pack_forget()
        self._stop_btn.config(state="normal", text="Stop")
        self._cancel_btn.config(state="normal")
        self._start_btn.pack(side="right", before=self._cancel_btn)
        if not stopped:
            self.root.destroy()
