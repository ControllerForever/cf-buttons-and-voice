"""Smooth widgets for the app window (12-15): switches and rounded buttons.

Tk draws shapes without smoothing, so these are painted with Pillow at 4x and
shrunk (clean edges at any Windows scale). Without Pillow everything falls
back to plain ttk widgets.
"""
import tkinter as tk

try:
    from PIL import Image, ImageDraw, ImageTk
except Exception:  # (no Pillow: plain widgets)
    Image = None

SS = 4  # supersampling


def ui_scale(root):
    try:
        return max(1.0, root.winfo_fpixels("1i") / 96.0)
    except Exception:
        return 1.0


def _rgba(hex_color, alpha=255):
    h = hex_color.lstrip("#")
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4)) + (alpha,)


def _rounded(w, h, r, fill, outline=None, width=0):
    im = Image.new("RGBA", (w * SS, h * SS), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    d.rounded_rectangle((0, 0, w * SS - 1, h * SS - 1), radius=r * SS, fill=_rgba(fill),
                        outline=_rgba(outline) if outline else None, width=width * SS)
    return im.resize((w, h), Image.LANCZOS)


def _switch(w, h, on, C, hover=False):
    im = Image.new("RGBA", (w * SS, h * SS), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    track = C["blue"] if on else ("#3a4558" if hover else C["line"])
    d.rounded_rectangle((0, 0, w * SS - 1, h * SS - 1), radius=h * SS // 2, fill=_rgba(track))
    pad = max(2, h // 8) * SS
    k = h * SS - 2 * pad
    x = w * SS - pad - k if on else pad
    d.ellipse((x, pad, x + k, pad + k), fill=_rgba("#ffffff" if on else "#c9d1dc"))
    return im.resize((w, h), Image.LANCZOS)


class Art:
    """The painted images, made once at the window's scale (kept alive here)."""

    def __init__(self, root, C):
        self.ok = Image is not None
        self.C = C
        if not self.ok:
            return
        s = ui_scale(root)
        self.s = s
        sw, sh = int(round(38 * s)), int(round(22 * s))
        self.switch = {(on, hv): ImageTk.PhotoImage(_switch(sw, sh, on, C, hv), master=root)
                       for on in (True, False) for hv in (True, False)}
        r = int(round(6 * s))
        bw, bh = int(round(40 * s)), int(round(28 * s))
        self.btn = {}
        for name, fill, act in (("Accent", C["blue"], C["blue2"]), ("Ghost", C["pan2"], C["line"])):
            self.btn[name] = (ImageTk.PhotoImage(_rounded(bw, bh, r, fill), master=root),
                              ImageTk.PhotoImage(_rounded(bw, bh, r, act), master=root))
        self.card = ImageTk.PhotoImage(_rounded(int(60 * s), int(40 * s), int(round(9 * s)), C["pan"], C["line"], 1), master=root)
        self.border = r + 1


def style_buttons(st, art, C):
    """Rounded Accent / Ghost buttons from the painted images."""
    if not art.ok:
        return
    for name in ("Accent", "Ghost"):
        norm, act = art.btn[name]
        el = "%s.rbtn" % name
        try:
            st.element_create(el, "image", norm, ("pressed", act), ("active", act), border=art.border, sticky="nsew")
        except tk.TclError:
            pass  # (already made)
        st.layout("%s.TButton" % name, [(el, {"sticky": "nsew", "children": [
            ("Button.padding", {"sticky": "nsew", "children": [("Button.label", {"sticky": "nsew"})]})]})])
        st.configure("%s.TButton" % name, padding=(int(8 * art.s), int(1 * art.s)), anchor="center",
                     foreground="#06121f" if name == "Accent" else C["ink"])


class Switch(tk.Label):
    """An on/off switch tied to a BooleanVar; command() after each flip."""

    def __init__(self, parent, art, var, command=None):
        tk.Label.__init__(self, parent, bg=parent["bg"], bd=0, cursor="hand2")
        self.art, self.var, self.command, self.hover = art, var, command, False
        self.bind("<Button-1>", self.flip)
        self.bind("<Enter>", lambda e: self._hover(True))
        self.bind("<Leave>", lambda e: self._hover(False))
        var.trace_add("write", lambda *a: self.draw())
        self.draw()

    def _hover(self, on):
        self.hover = on
        self.draw()

    def draw(self):
        self.configure(image=self.art.switch[(bool(self.var.get()), self.hover)])

    def flip(self, _=None):
        self.var.set(not self.var.get())
        if self.command:
            self.command()


class Tip:
    """(3.11 revamp) a hint that shows on hover instead of a grey line under every row."""

    def __init__(self, widget, text, C):
        self.w, self.text, self.C, self.win, self.job = widget, text, C, None, None
        widget.bind("<Enter>", self.enter, add="+")
        widget.bind("<Leave>", self.leave, add="+")
        widget.bind("<ButtonPress>", self.leave, add="+")

    def enter(self, _=None):
        self.leave()
        self.job = self.w.after(350, self.show)

    def show(self):
        self.job = None
        try:
            win = tk.Toplevel(self.w)
            win.overrideredirect(True)
            win.attributes("-topmost", True)
            tk.Label(win, text=self.text, bg=self.C["pan2"], fg=self.C["ink"], font=("Segoe UI", 9), padx=9, pady=6,
                     wraplength=340, justify="left", highlightthickness=1,
                     highlightbackground=self.C["line"]).pack()
            win.update_idletasks()
            x = min(self.w.winfo_rootx(), self.w.winfo_screenwidth() - win.winfo_reqwidth() - 8)
            win.geometry("+%d+%d" % (x, self.w.winfo_rooty() + self.w.winfo_height() + 4))
            self.win = win
        except tk.TclError:
            pass

    def leave(self, _=None):
        if self.job:
            self.w.after_cancel(self.job)
            self.job = None
        if self.win is not None:
            try:
                self.win.destroy()
            except tk.TclError:
                pass
            self.win = None


def tip(widget, text, C):
    return Tip(widget, text, C)


def icon_button(parent, glyph, command, C, hover=None, hint=None):
    """A small flat icon (Segoe MDL2 Assets) that acts as a button."""
    w = tk.Label(parent, text=glyph, font=("Segoe MDL2 Assets", 10), fg=C["dim"], bg=parent["bg"], cursor="hand2",
                 padx=6, pady=2)
    w.bind("<Button-1>", lambda e: command())
    w.bind("<Enter>", lambda e: w.configure(fg=hover or C["ink"]))
    w.bind("<Leave>", lambda e: w.configure(fg=C["dim"]))
    if hint:
        Tip(w, hint, C)
    return w


def clear(card):
    """Empty a card before its rows are drawn again."""
    for w in card.winfo_children():
        w.destroy()
    card._cf_rows = 0


def row(parent, C, title, sub=None):
    """A settings row inside a card: name (and a hover hint) on the left; returns (frame, right side).
    Rows after the first get a thin divider. frame.title / .line / .left give the parts."""
    bg = parent["bg"]
    if getattr(parent, "_cf_rows", 0):
        tk.Frame(parent, bg=C["line"], height=1).pack(fill="x", padx=14)
    parent._cf_rows = getattr(parent, "_cf_rows", 0) + 1
    f = tk.Frame(parent, bg=bg)
    f.pack(fill="x", padx=14, pady=7)
    left = tk.Frame(f, bg=bg)
    left.pack(side="left", fill="x", expand=True)
    line = tk.Frame(left, bg=bg)
    line.pack(anchor="w")
    t = tk.Label(line, text=title, fg=C["ink"], bg=bg, font=("Segoe UI", 10), anchor="w")
    t.pack(side="left")
    if sub:
        i = tk.Label(line, text="\u24d8", fg=C["dim"], bg=bg, font=("Segoe UI", 9))
        i.pack(side="left", padx=(6, 0))
        Tip(i, sub, C)
        Tip(t, sub, C)
    right = tk.Frame(f, bg=bg)
    right.pack(side="right")
    f.title, f.line, f.left = t, line, left
    return f, right


def toggle_row(parent, C, art, title, var, command, sub=None):
    f, right = row(parent, C, title, sub)
    if art.ok:
        Switch(right, art, var, command).pack(side="right")
    else:
        from tkinter import ttk
        ttk.Checkbutton(right, variable=var, command=command).pack(side="right")
    # (clicking the words flips it too)
    for w in (f, f.left, f.title):
        w.configure(cursor="hand2")
        w.bind("<Button-1>", lambda e: (var.set(not var.get()), command and command()))
    return f
