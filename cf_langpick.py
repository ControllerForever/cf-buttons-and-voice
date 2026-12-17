"""The language picker (12-16): pick the language you speak, see the engines
ranked on real WoW chat lines, switch with a bit of ceremony, try a line.

It slides in over the main window. Drawn with Pillow (smooth edges) on Tk
canvases; without Pillow the app keeps its simple language row.
"""
import difflib
import math
import time
import tkinter as tk

import cf_backbuttons_core as core
import cf_voice

try:
    from PIL import Image, ImageDraw, ImageTk
except Exception:
    Image = None

SS = 4
MEDALS = [("#f2c94c", "#7a5a00"), ("#c9d1dc", "#3c4656"), ("#d9905a", "#5a2e10")]


def _rgba(h, a=255):
    h = h.lstrip("#")
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4)) + (a,)


def _mix(a, b, t):
    """(pure) colour a -> b by t (0..1), as #rrggbb."""
    a, b = _rgba(a)[:3], _rgba(b)[:3]
    return "#%02x%02x%02x" % tuple(int(round(x + (y - x) * max(0.0, min(1.0, t)))) for x, y in zip(a, b))


def _round(w, h, r, fill, outline=None, width=0):
    im = Image.new("RGBA", (w * SS, h * SS), (0, 0, 0, 0))
    ImageDraw.Draw(im).rounded_rectangle((width * SS // 2, width * SS // 2, w * SS - 1 - width * SS // 2,
                                          h * SS - 1 - width * SS // 2), radius=r * SS, fill=_rgba(fill) if fill else None,
                                         outline=_rgba(outline) if outline else None, width=width * SS)
    return im.resize((w, h), Image.LANCZOS)


def _circle(d, fill, ring=None, ring_w=0):
    im = Image.new("RGBA", (d * SS, d * SS), (0, 0, 0, 0))
    dr = ImageDraw.Draw(im)
    dr.ellipse((0, 0, d * SS - 1, d * SS - 1), fill=_rgba(fill))
    if ring:
        dr.ellipse((ring_w * SS // 2, ring_w * SS // 2, d * SS - 1 - ring_w * SS // 2, d * SS - 1 - ring_w * SS // 2),
                   outline=_rgba(ring), width=ring_w * SS)
    return im.resize((d, d), Image.LANCZOS)


def _check(d, fill):
    im = Image.new("RGBA", (d * SS, d * SS), (0, 0, 0, 0))
    dr = ImageDraw.Draw(im)
    dr.ellipse((0, 0, d * SS - 1, d * SS - 1), fill=_rgba(fill))
    w = max(2, d // 9) * SS
    dr.line([(d * SS * 0.27, d * SS * 0.52), (d * SS * 0.44, d * SS * 0.68), (d * SS * 0.74, d * SS * 0.35)],
            fill=(6, 18, 31, 255), width=w, joint="curve")
    return im.resize((d, d), Image.LANCZOS)


def _bar(w, h, frac, fill, back):
    im = Image.new("RGBA", (w * SS, h * SS), (0, 0, 0, 0))
    dr = ImageDraw.Draw(im)
    dr.rounded_rectangle((0, 0, w * SS - 1, h * SS - 1), radius=h * SS // 2, fill=_rgba(back))
    fw = int(w * SS * max(0.0, min(1.0, frac)))
    if fw > h * SS:
        dr.rounded_rectangle((0, 0, fw - 1, h * SS - 1), radius=h * SS // 2, fill=_rgba(fill))
    return im.resize((w, h), Image.LANCZOS)


class Picker:
    """picker = Picker(root, C, scale, config, voice, apply, status_var); picker.open()"""

    def __init__(self, root, C, scale, config, voice, apply, on_close=None):
        self.root, self.C, self.s = root, C, scale
        self.config, self.voice, self.apply, self.on_close = config, voice, apply, on_close
        self.imgs = []  # keep PhotoImages alive
        self.frame = None
        self.anim = {}

    # ---- helpers
    def px(self, v):
        return int(round(v * self.s))

    def photo(self, im):
        p = ImageTk.PhotoImage(im, master=self.root)
        self.imgs.append(p)
        return p

    def after(self, ms, fn, key=None):
        job = self.root.after(ms, fn)
        if key:
            old = self.anim.get(key)
            if old:
                try:
                    self.root.after_cancel(old)
                except Exception:
                    pass
            self.anim[key] = job
        return job

    # ---- open / close
    def open(self):
        global _last
        _last = self  # (the preview script drives it)
        if self.frame is not None:
            return
        C = self.C
        self.lang = self.config.get("talk_language", "en")
        self.engine = self.config.get("talk_model")
        if self.engine not in core.engines_for(self.lang):
            self.engine = core.best_engine(self.lang)
        f = tk.Frame(self.root, bg=C["bg"])
        self.frame = f
        f.place(x=0, y=self.px(40), relwidth=1, relheight=1)
        f.lift()
        self.build()
        self._slide(40, 0, time.time(), 0.22)

    def _slide(self, start, end, t0, dur, then=None):
        t = min(1.0, (time.time() - t0) / dur)
        e = 1 - (1 - t) ** 3  # ease out
        y = start + (end - start) * e
        if self.frame is None:
            return
        self.frame.place_configure(y=self.px(y))
        if t < 1:
            self.after(12, lambda: self._slide(start, end, t0, dur, then), "slide")
        elif then:
            then()

    def close(self):
        if self.frame is None:
            return

        def gone():
            if self.frame is not None:
                self.frame.destroy()
            self.frame = None
            for job in self.anim.values():
                try:
                    self.root.after_cancel(job)
                except Exception:
                    pass
            self.anim = {}
            self.imgs = []
            if self.on_close:
                self.on_close()
        self._slide(0, 60, time.time(), 0.16, gone)

    # ---- layout
    def build(self):
        C, f = self.C, self.frame
        for w in f.winfo_children():
            w.destroy()
        head = tk.Frame(f, bg=C["bg"])
        head.pack(fill="x", padx=self.px(18), pady=(self.px(14), self.px(4)))
        back = tk.Label(head, text="‹  Back", fg=C["mut"], bg=C["bg"], font=("Segoe UI Semibold", 10), cursor="hand2")
        back.pack(anchor="w")
        back.bind("<Button-1>", lambda e: self.close())
        back.bind("<Enter>", lambda e: back.configure(fg=C["ink"]))
        back.bind("<Leave>", lambda e: back.configure(fg=C["mut"]))
        tk.Label(head, text="Language", fg=C["ink"], bg=C["bg"], font=("Georgia", 19, "bold")).pack(anchor="w", pady=(self.px(4), 0))
        tk.Label(head, text="Pick the language you speak. Engines are ranked on real WoW chat lines.",
                 fg=C["mut"], bg=C["bg"]).pack(anchor="w")

        # (3.10, umbisan on a 900p ROG Ally: the Use / Try it buttons were off the
        # bottom) the buttons stay pinned at the bottom; the middle scrolls.
        self.foot = tk.Frame(f, bg=C["bg"])
        self.foot.pack(side="bottom", fill="x", padx=self.px(18), pady=(self.px(8), self.px(14)))
        tk.Frame(f, bg=C["line"], height=1).pack(side="bottom", fill="x", padx=self.px(18))
        holder = tk.Frame(f, bg=C["bg"])
        holder.pack(side="top", fill="both", expand=True)
        cv = tk.Canvas(holder, bg=C["bg"], highlightthickness=0, bd=0)
        from tkinter import ttk as _ttk
        bar = _ttk.Scrollbar(holder, orient="vertical", command=cv.yview, style="CF.Vertical.TScrollbar")
        cv.configure(yscrollcommand=bar.set)
        cv.pack(side="left", fill="both", expand=True)
        mid = tk.Frame(cv, bg=C["bg"])
        item = cv.create_window(0, 0, window=mid, anchor="nw")
        fit = {"v": None}

        def fits(_=None):
            cv.configure(scrollregion=(0, 0, mid.winfo_reqwidth(), mid.winfo_reqheight()))
            ok = mid.winfo_reqheight() <= cv.winfo_height() + 1
            if ok != fit["v"]:
                fit["v"] = ok
                if ok:
                    bar.pack_forget()
                    cv.yview_moveto(0)
                else:
                    bar.pack(side="right", fill="y", before=cv)
        mid.bind("<Configure>", fits)
        cv.bind("<Configure>", lambda e: (cv.itemconfigure(item, width=e.width), fits()))

        def wheel(e):
            if not fit["v"] and self.frame is not None:
                w = self.root.winfo_containing(e.x_root, e.y_root)
                while w is not None and w is not cv:
                    w = w.master
                if w is cv:
                    cv.yview_scroll(int(-e.delta / 120) or (-1 if e.delta > 0 else 1), "units")
                    return "break"
        self.root.bind_all("<MouseWheel>", wheel, add="+")
        grid = tk.Frame(mid, bg=C["bg"])
        grid.pack(fill="x", padx=self.px(18), pady=(self.px(12), self.px(4)))
        self.tiles = {}
        cols = self.cols = 6 if len(core.LANGUAGES) > 10 else 5
        for i, (code, name) in enumerate(core.LANGUAGES):
            t = self.tile(grid, code, name)
            t.grid(row=i // cols, column=i % cols, padx=self.px(4), pady=self.px(4))
            self.tiles[code] = t
        for c in range(cols):
            grid.columnconfigure(c, weight=1)

        self.engine_head = tk.Label(mid, fg=C["gold"], bg=C["bg"], font=("Segoe UI Semibold", 9))
        self.engine_head.pack(anchor="w", padx=self.px(18), pady=(self.px(12), self.px(2)))
        self.engine_box = tk.Frame(mid, bg=C["bg"])
        self.engine_box.pack(fill="x", padx=self.px(18), pady=(0, self.px(8)))
        self.paint_engines()
        self.paint_foot()

    # ---- language tiles
    def tile(self, parent, code, name):
        C = self.C
        avail = max(self.px(480), self.root.winfo_width() - self.px(36))
        cols = getattr(self, "cols", 5)
        w, h = int((avail - self.px(8) * cols) / cols), self.px(100)
        cv = tk.Canvas(parent, width=w, height=h, bg=C["bg"], highlightthickness=0, cursor="hand2")
        greet, _sample, color = core.LANG_INFO[code]
        bgs = {k: self.photo(_round(w, h, self.px(12), fill, out, ow)) for k, (fill, out, ow) in
               {"normal": (C["pan"], C["line"], 1), "hover": (C["pan2"], "#3a4558", 1),
                "on": (C["pan2"], C["blue"], max(2, self.px(2))),
                "glow": (_mix(C["blue"], C["pan2"], 0.55), C["blue2"], max(2, self.px(3))),
                "glow2": (_mix(C["blue"], C["pan2"], 0.75), C["blue2"], max(2, self.px(2)))}.items()}
        badge = self.photo(_circle(self.px(34), _mix(color, C["pan"], 0.55), color, max(1, self.px(2))))
        check = self.photo(_check(self.px(18), C["blue"]))
        cv.create_image(0, 0, image=bgs["normal"], anchor="nw", tags="bg")
        cv.create_image(w // 2, self.px(28), image=badge)
        cv.create_text(w // 2, self.px(28), text=code.upper(), fill="#ffffff", font=("Segoe UI Semibold", 10))
        cv.create_text(w // 2, self.px(62), text=name, fill=C["ink"], font=("Segoe UI Semibold", 10))
        cv.create_text(w // 2, self.px(80), text=greet, fill=C["mut"], font=("Segoe UI", 9))
        cv.create_image(w - self.px(14), self.px(14), image=check, tags="check", state="hidden")
        cv.state = {"bgs": bgs, "hover": False}

        def paint():
            on = code == self.lang
            cv.itemconfigure("bg", image=bgs["on" if on else ("hover" if cv.state["hover"] else "normal")])
            cv.itemconfigure("check", state="normal" if on else "hidden")
        cv.paint = paint
        cv.bind("<Enter>", lambda e: (cv.state.update(hover=True), paint()))
        cv.bind("<Leave>", lambda e: (cv.state.update(hover=False), paint()))
        cv.bind("<Button-1>", lambda e: self.pick_lang(code))
        paint()
        return cv

    def pick_lang(self, code):
        if code == self.lang:
            return
        self.lang = code
        cur = self.config.get("talk_model")
        self.engine = cur if (code == self.config.get("talk_language") and cur in core.engines_for(code)) else core.best_engine(code)
        for t in self.tiles.values():
            t.paint()
        self.pop(self.tiles[code])
        self.paint_engines(animate=True)
        self.paint_foot()

    def pop(self, cv):
        """A quick glow on the chosen tile: bright, then settles to its blue edge."""
        bgs = cv.state["bgs"]
        seq = ["glow", "glow2", "glow", "on"]

        def step(i=0):
            if i >= len(seq) or not cv.winfo_exists():
                return
            cv.itemconfigure("bg", image=bgs[seq[i]])
            self.after(70, lambda: step(i + 1))
        step()

    # ---- engine cards
    def paint_engines(self, animate=False):
        C = self.C
        for w in self.engine_box.winfo_children():
            w.destroy()
        name = core.LANGUAGE_NAME[self.lang]
        self.engine_head.configure(text=("ENGINES FOR %s  ·  BEST FIRST" % name.upper()))
        measured = core.RANKING.get(self.lang, {})
        engines = core.ranked_engines(self.lang)
        best = core.best_engine(self.lang)
        errs = [measured[e][0] for e in engines if e in measured]
        waits = [measured[e][1] for e in engines if e in measured]
        self.cards = []
        for i, e in enumerate(engines):
            card = self.engine_card(self.engine_box, i, e, measured.get(e), e == best, errs, waits)
            card.pack(fill="x", pady=self.px(3))
            self.cards.append((e, card))
            if animate:
                card.pack_forget()
                self.after(40 * i + 20, lambda c=card: c.pack(fill="x", pady=self.px(3)))

    def engine_card(self, parent, i, engine, m, recommended, errs, waits):
        C = self.C
        w, h = max(self.px(480), self.root.winfo_width() - self.px(36)), self.px(56)
        cv = tk.Canvas(parent, height=h, bg=C["bg"], highlightthickness=0, cursor="hand2")
        on = engine == self.engine
        bg = self.photo(_round(w, h, self.px(10), C["pan2"] if on else C["pan"], C["blue"] if on else C["line"],
                               max(2, self.px(2)) if on else 1))
        cv.create_image(0, 0, image=bg, anchor="nw")
        if m is not None and i < 3:
            fill, txt = MEDALS[i]
            cv.create_image(self.px(28), h // 2, image=self.photo(_circle(self.px(30), fill)))
            cv.create_text(self.px(28), h // 2, text=str(i + 1), fill=txt, font=("Segoe UI Black", 11))
        else:
            cv.create_image(self.px(28), h // 2, image=self.photo(_circle(self.px(30), C["line"])))
            cv.create_text(self.px(28), h // 2, text=str(i + 1) if m else "–", fill=C["mut"], font=("Segoe UI Semibold", 10))
        nm = core.ENGINE_SHORT.get(engine, core.MODELS.get(engine, engine))
        cv.create_text(self.px(54), self.px(19), text=nm, anchor="w", fill=C["ink"], font=("Segoe UI Semibold", 11))
        if recommended:
            pill_w = self.px(104)
            x = self.px(54)
            cv.create_image(x, self.px(39), image=self.photo(_round(pill_w, self.px(17), self.px(8), "#3d3215", C["gold"], 1)), anchor="w")
            cv.create_text(x + pill_w // 2, self.px(39), text="★ RECOMMENDED", fill=C["gold"], font=("Segoe UI Semibold", 7))
        if m is None:
            cv.create_text(self.px(54), self.px(39), text="Not tested on WoW lines yet", anchor="w", fill=C["dim"], font=("Segoe UI", 9))
        else:
            err, wait = m
            acc = max(0.0, 100.0 - err)
            # accuracy bar: worst measured = 35%, best = 100% of the bar
            lo, hi = max(errs), min(errs)
            a_frac = 1.0 if lo == hi else 0.35 + 0.65 * (lo - err) / (lo - hi)
            s_frac = max(0.08, min(1.0, 0.25 / max(0.1, wait)))
            bw = self.px(110)
            x0 = w - self.px(300)
            cv.create_text(x0, self.px(19), text="Accuracy", anchor="w", fill=C["dim"], font=("Segoe UI", 8))
            cv.create_image(x0 + self.px(52), self.px(19), image=self.photo(_bar(bw, self.px(6), a_frac, C["grn"], C["line"])), anchor="w")
            cv.create_text(x0 + self.px(52) + bw + self.px(8), self.px(19), text="%.1f%%" % acc, anchor="w", fill=C["ink"], font=("Segoe UI Semibold", 9))
            cv.create_text(x0, self.px(38), text="Speed", anchor="w", fill=C["dim"], font=("Segoe UI", 8))
            cv.create_image(x0 + self.px(52), self.px(38), image=self.photo(_bar(bw, self.px(6), s_frac, C["blue"], C["line"])), anchor="w")
            cv.create_text(x0 + self.px(52) + bw + self.px(8), self.px(38), text="%.1f s" % wait, anchor="w", fill=C["ink"], font=("Segoe UI Semibold", 9))
            note = "Most accurate" if i == 0 else ("Fastest" if wait == min(waits) else "")
            if wait > 3:
                note = "Accurate but slow"
            if note and not recommended:
                cv.create_text(self.px(54), self.px(39), text=note, anchor="w", fill=C["mut"], font=("Segoe UI", 9))
        cv.bind("<Button-1>", lambda e: self.pick_engine(engine))
        return cv

    def pick_engine(self, engine):
        self.engine = engine
        self.paint_engines()
        self.paint_foot()

    # ---- the footer: use / switching / ready / try it
    def paint_foot(self):
        from tkinter import ttk
        C = self.C
        for w in self.foot.winfo_children():
            w.destroy()
        same = (self.lang == self.config.get("talk_language", "en") and self.engine == self.config.get("talk_model"))
        name = core.LANGUAGE_NAME[self.lang]
        row = tk.Frame(self.foot, bg=C["bg"])
        row.pack(fill="x")
        if same:
            tk.Label(row, text="✓  You're using %s with %s" % (name, core.ENGINE_SHORT.get(self.engine, self.engine)),
                     fg=C["grn"], bg=C["bg"], font=("Segoe UI Semibold", 10)).pack(side="left")
            ttk.Button(row, style="Ghost.TButton", text="Try it", command=self.try_it).pack(side="right")
        else:
            ttk.Button(row, style="Accent.TButton", text="Use %s" % name, command=self.switch).pack(side="right")
            tk.Label(row, text="with %s" % core.ENGINE_SHORT.get(self.engine, self.engine), fg=C["mut"], bg=C["bg"]).pack(side="right", padx=self.px(10))

    def switch(self):
        C = self.C
        for w in self.foot.winfo_children():
            w.destroy()
        name = core.LANGUAGE_NAME[self.lang]
        tk.Label(self.foot, text="Setting up %s..." % name, fg=C["ink"], bg=C["bg"], font=("Segoe UI Semibold", 11)).pack(anchor="w")
        bar_w = max(self.px(300), self.foot.winfo_width() or self.px(500))
        cv = tk.Canvas(self.foot, height=self.px(8), width=bar_w, bg=C["bg"], highlightthickness=0)
        cv.pack(fill="x", pady=(self.px(6), self.px(4)))
        self.detail = tk.Label(self.foot, text="", fg=C["mut"], bg=C["bg"])
        self.detail.pack(anchor="w")
        track = self.photo(_bar(bar_w, self.px(8), 0, C["blue"], C["line"]))
        shine = self.photo(_bar(self.px(120), self.px(8), 1, C["blue2"], C["line"]))
        cv.create_image(0, 0, image=track, anchor="nw")
        cv.create_image(-self.px(120), 0, image=shine, anchor="nw", tags="shine")
        target_lang, target_engine = self.lang, self.engine
        self.apply(target_lang, target_engine)
        t0 = time.time()

        def tick():
            if self.frame is None:
                return
            x = ((time.time() - t0) * self.px(420)) % (bar_w + self.px(120)) - self.px(120)
            cv.coords("shine", x, 0)
            v = self.voice
            msg = getattr(v, "last_status", "") or ""
            if msg:
                nice = msg.replace("Speech engine: ", "")
                for key, short in core.ENGINE_SHORT.items():
                    nice = nice.replace(" %s " % key, " %s " % short).replace(" %s." % key, " %s." % short)
                nice = core.MODELS.get(target_engine, "") and nice.replace(core.MODELS[target_engine], core.ENGINE_SHORT.get(target_engine, target_engine))
                self.detail.configure(text=nice[:1].upper() + nice[1:])
            ready = (v.model is not None and v.model_name == target_engine and (v.model_lang or (None,))[0] == target_lang and not v.loading)
            failed = not v.loading and v.model_name != target_engine and time.time() - t0 > 2
            if ready:
                self.celebrate()
                return
            if failed:
                self.detail.configure(text="That engine didn't load - %s" % msg, fg=C["red"])
                return
            self.after(30, tick, "switch")
        tick()

    def celebrate(self):
        from tkinter import ttk
        C = self.C
        name = core.LANGUAGE_NAME[self.lang]
        _greet, sample, color = core.LANG_INFO[self.lang]
        for w in self.foot.winfo_children():
            w.destroy()
        W = max(self.px(480), self.foot.winfo_width())
        H = self.px(214)
        cv = tk.Canvas(self.foot, width=W, height=H, bg=C["bg"], highlightthickness=0)
        cv.pack(fill="x")
        cv.create_image(0, 0, image=self.photo(_round(W, H, self.px(14), C["pan"], _mix(color, C["pan"], 0.4), max(1, self.px(1)))), anchor="nw")
        cx, cy = W // 2, self.px(52)
        ring = cv.create_oval(cx, cy, cx, cy, outline=color, width=max(2, self.px(2)))
        check = cv.create_image(cx, cy, image=self.photo(_check(self.px(56), C["grn"])))
        cv.create_text(cx, self.px(104), text="%s is ready!" % name, fill=C["ink"], font=("Georgia", 17, "bold"))
        cv.create_text(cx, self.px(130), text="Hold your talk button and speak %s." % name, fill=C["mut"], font=("Segoe UI", 10))
        cv.create_text(cx, self.px(162), text="TRY SAYING", fill=C["dim"], font=("Segoe UI Semibold", 8))
        cv.create_text(cx, self.px(186), text="\u00bb %s \u00ab" % sample, fill=color, font=("Segoe UI Semibold", 15))
        cv.tag_raise(check)
        if self.config.get("talk_sounds", True):
            cf_voice.beep("ready")
        palette = [color, C["gold"], C["blue2"], C["grn"], "#ffffff", color]
        sparks = []
        n = 56
        for k in range(n):
            ang = (k / float(n)) * math.tau + (k % 4) * 0.13
            sp = self.px(2.6 + (k * 37 % 13) / 3.0)
            r = self.px(1.6 + (k % 4) * 0.7)
            sid = cv.create_oval(cx - r, cy - r, cx + r, cy + r, fill=palette[k % len(palette)], outline="")
            sparks.append([sid, float(cx), float(cy), math.cos(ang) * sp, math.sin(ang) * sp - self.px(1.4), palette[k % len(palette)], r])
        cv.tag_raise(check)
        t0 = time.time()

        def burst():
            t = (time.time() - t0) / 1.15
            if t >= 1 or self.frame is None:
                for s_ in sparks:
                    cv.delete(s_[0])
                cv.delete(ring)
                return
            for s_ in sparks:
                s_[1] += s_[3]
                s_[2] += s_[4]
                s_[4] += self.px(0.13)
                s_[3] *= 0.975
                cv.coords(s_[0], s_[1] - s_[6], s_[2] - s_[6], s_[1] + s_[6], s_[2] + s_[6])
                cv.itemconfigure(s_[0], fill=_mix(s_[5], C["pan"], t ** 1.5))
            rr = self.px(30) + t * self.px(70)
            cv.coords(ring, cx - rr, cy - rr, cx + rr, cy + rr)
            cv.itemconfigure(ring, outline=_mix(color, C["pan"], min(1.0, t * 1.4)))
            self.after(16, burst, "burst")
        burst()
        row = tk.Frame(self.foot, bg=C["bg"])
        row.pack(fill="x", pady=(self.px(10), 0))
        ttk.Button(row, style="Accent.TButton", text="Done", command=self.close).pack(side="right")
        ttk.Button(row, style="Ghost.TButton", text="Try it now", command=self.try_it).pack(side="right", padx=self.px(8))
        self.paint_engines()

    def try_it(self):
        C = self.C
        _greet, sample, color = core.LANG_INFO[self.lang]
        for w in self.foot.winfo_children():
            w.destroy()
        tk.Label(self.foot, text="Listening... say:", fg=C["mut"], bg=C["bg"]).pack(anchor="w")
        tk.Label(self.foot, text="» %s «" % sample, fg=color, bg=C["bg"], font=("Segoe UI Semibold", 14)).pack(anchor="w")
        W = max(self.px(480), self.foot.winfo_width())
        cv = tk.Canvas(self.foot, width=W, height=self.px(40), bg=C["bg"], highlightthickness=0)
        cv.pack(fill="x", pady=self.px(6))
        n = 28
        bw = self.px(6)
        bars = [cv.create_rectangle(0, 0, 0, 0, fill=C["blue"], outline="") for _ in range(n)]
        levels = [0.0] * n
        state = {"level": 0.0, "done": None, "t0": time.time()}

        def level(v):
            state["level"] = v

        def done(text, err):
            state["done"] = (text, err)

        cf_voice.try_phrase(self.voice, self.config.get("talk_mic"), 4, level, done)

        def tick():
            if self.frame is None:
                return
            levels.pop(0)
            levels.append(state["level"])
            for i, b in enumerate(bars):
                hgt = max(self.px(3), int(levels[i] * self.px(36)))
                x = self.px(4) + i * (bw + self.px(4))
                cv.coords(b, x, self.px(20) - hgt // 2, x + bw, self.px(20) + hgt // 2)
                cv.itemconfigure(b, fill=_mix(C["line"], color, min(1.0, levels[i] * 1.5)))
            if state["done"]:
                self.show_try(*state["done"])
                return
            self.after(40, tick, "try")
        tick()

    def show_try(self, text, err):
        from tkinter import ttk
        C = self.C
        _greet, sample, color = core.LANG_INFO[self.lang]
        for w in self.foot.winfo_children():
            w.destroy()
        if err:
            tk.Label(self.foot, text="Couldn't try it: %s" % err, fg=C["red"], bg=C["bg"], wraplength=self.px(480), justify="left").pack(anchor="w")
        else:
            def plain(t):
                return "".join(ch for ch in t.lower() if ch.isalnum())
            score = difflib.SequenceMatcher(None, plain(sample), plain(text or "")).ratio() if text else 0
            verdict, col = (("Perfect!", C["grn"]) if score > 0.9 else ("So close!", C["gold"]) if score > 0.6
                            else ("Heard something else - try again", C["mut"]) if text else ("Didn't hear anything - try again", C["mut"]))
            tk.Label(self.foot, text=verdict, fg=col, bg=C["bg"], font=("Georgia", 14, "bold")).pack(anchor="w")
            tk.Label(self.foot, text="It heard:", fg=C["dim"], bg=C["bg"]).pack(anchor="w", pady=(self.px(4), 0))
            tk.Label(self.foot, text="“%s”" % (text or "…"), fg=C["ink"], bg=C["bg"], font=("Segoe UI Semibold", 13),
                     wraplength=self.px(480), justify="left").pack(anchor="w")
            if score > 0.9 and self.config.get("talk_sounds", True):
                cf_voice.beep("ready")
        row = tk.Frame(self.foot, bg=C["bg"])
        row.pack(fill="x", pady=(self.px(8), 0))
        ttk.Button(row, style="Accent.TButton", text="Done", command=self.close).pack(side="right")
        ttk.Button(row, style="Ghost.TButton", text="Try again", command=self.try_it).pack(side="right", padx=self.px(8))
