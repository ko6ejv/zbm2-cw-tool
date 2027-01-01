"""Shared look & feel: amber DOS theme, fonts, hover help."""
import os
import sys
import tkinter as tk
from tkinter import ttk

import macos

HERE = os.path.dirname(os.path.abspath(sys.argv[0]))
RES = getattr(sys, '_MEIPASS', HERE)

# ---- HAMKIT-style CRT themes: black screen, one phosphor colour ----
def _hx(c):
    return tuple(int(c[i:i + 2], 16) for i in (1, 3, 5))


def _mix(c, k, to=(0, 0, 0)):
    a = _hx(c)
    return '#%02x%02x%02x' % tuple(round(t + (x - t) * k) for x, t in zip(a, to))


def _make(fg, acc, tx='#ff3c00'):
    return dict(BG='#000000', PANEL=_mix(fg, .08), FG=fg, DIM=_mix(fg, .56), ACC=acc, RX=fg, TX=tx,
                HOVER=_mix(fg, .165), LOW=_mix(fg, .35), SEND_HI=_mix(acc, .7, (255, 255, 255)),
                SEND_OFF=_mix(fg, .23), STOP_HI=_mix(tx, .8, (255, 255, 255)))


# Name shown in the picker -> palette. AMBER is the original look, kept byte-for-byte.
THEMES = {
    'AMBER': dict(BG='#000000', PANEL='#140b00', FG='#ffb000', DIM='#8a5a00', ACC='#ff8c00', RX='#ffb000',
                  TX='#ff3c00', HOVER='#2a1a00', LOW='#5a3a00', SEND_HI='#ffb347', SEND_OFF='#3a2400',
                  STOP_HI='#ff6a33'),
    'GREEN': _make('#33ff66', '#00d84a'),
    'CYAN': _make('#33eeff', '#00c4e0'),
    'BLUE': _make('#6ab4ff', '#3a8cff'),
    'PURPLE': _make('#cc99ff', '#a764ff'),
    'ORANGE-RED': _make('#ff7a40', '#ff4a1a', '#fff000'),
    'WHITE': dict(_make('#e6e6e6', '#ffffff'), SEND_HI='#c8c8c8'),
}
ROLES = tuple(THEMES['AMBER'])


def _saved_theme():
    try:
        import json
        from config import CFG_PATH
        with open(CFG_PATH) as f:
            t = str(json.load(f).get('theme', 'AMBER')).upper()
        return t if t in THEMES else 'AMBER'
    except Exception:
        return 'AMBER'


THEME = _saved_theme()
BG, PANEL, FG, DIM, ACC, RX, TX, HOVER, LOW, SEND_HI, SEND_OFF, STOP_HI = (THEMES[THEME][k] for k in ROLES)
DOS = 'Px437 IBM VGA 8x16'   # IBM VGA text-mode font (bundled, CC BY-SA 4.0, VileR / int10h.org)
UI = DOS
PIX = DOS
SCALE = 1.0          # text size multiplier, set once at startup from cfg 'text_size' (before widgets are built)


_FONTS = {}


def _prune():
    if _FONTS and next(iter(_FONTS.values()))._tk is not getattr(tk._default_root, 'tk', None):
        _FONTS.clear()                      # a new Tk root (tests, restart): old fonts died with the old one


def F(n, style=''):
    """Shared named font, base size n (Tk pixels, negative). Every widget using it follows set_scale()."""
    import tkinter.font as tkfont
    _prune()
    key = (n, style)
    f = _FONTS.get(key)
    if f is None:
        f = _FONTS[key] = tkfont.Font(family=UI, size=px(n), weight='bold' if 'bold' in style else 'normal')
    return f


def set_scale(v):
    """Change the text size everywhere at once (named fonts re-lay-out every widget)."""
    global SCALE
    v = max(0.75, min(3.0, float(v)))
    if v == SCALE:
        return False
    SCALE = v
    _prune()
    for (n, _), f in _FONTS.items():
        f.configure(size=px(n))
    return True


def px(n):
    """Font size in pixels (negative, Tk style) scaled; snapped to 4 px so the VGA font stays crisp."""
    v = abs(n) * SCALE
    return -max(8, int(round(v / 4.0)) * 4)


def load_fonts():
    """Register bundled fonts (Windows / macOS: this process only; Linux: user font folder)."""
    fdir = os.path.join(RES, 'fonts')
    if macos.MAC:
        names = [f for f in sorted(os.listdir(fdir)) if f.endswith('.ttf')] if os.path.isdir(fdir) else []
        if names and all([macos.load_font(os.path.join(fdir, f)) for f in names]):
            return                          # otherwise copy them, like Linux
    if os.name != 'nt':
        import shutil
        import subprocess
        dest = os.path.expanduser('~/Library/Fonts' if sys.platform == 'darwin' else '~/.local/share/fonts')
        try:
            os.makedirs(dest, exist_ok=True)
            new = False
            for f in ('Px437_IBM_VGA_8x16.ttf', 'VT323-Regular.ttf', 'PressStart2P-Regular.ttf'):
                src, dst = os.path.join(fdir, f), os.path.join(dest, f)
                if os.path.exists(src) and not os.path.exists(dst):
                    shutil.copy(src, dst)
                    new = True
            if new and shutil.which('fc-cache'):
                subprocess.run(['fc-cache', '-f', dest], capture_output=True, timeout=30)
        except Exception:
            pass
        return
    if os.name == 'nt':
        import ctypes
        for f in ('Px437_IBM_VGA_8x16.ttf', 'VT323-Regular.ttf', 'PressStart2P-Regular.ttf'):
            p = os.path.join(fdir, f)
            if os.path.exists(p):
                ctypes.windll.gdi32.AddFontResourceExW(p, 0x10, 0)   # FR_PRIVATE


def caps(var):
    """Keep a StringVar in CAPITALS (typed or filled in by lookups) - CW has no lower case."""
    def up(*_):
        v = var.get()
        if v != v.upper():
            var.set(v.upper())
    var.trace_add('write', up)
    up()
    return var


def apply_theme(root):
    st = ttk.Style(root)
    st.theme_use('clam')
    base = F(-16)
    st.configure('.', background=BG, foreground=FG, fieldbackground=PANEL, font=base,
                 bordercolor=DIM, lightcolor=BG, darkcolor=BG, troughcolor=PANEL,
                 selectbackground=ACC, selectforeground=BG, insertcolor=FG, arrowcolor=ACC)
    st.configure('TLabel', background=BG, foreground=FG)
    st.configure('Dim.TLabel', foreground=DIM)
    st.configure('Big.TLabel', font=F(-48), foreground=ACC)
    st.configure('TButton', background=BG, foreground=FG, bordercolor=FG, padding=(10, 2),
                 relief='solid', borderwidth=2, font=F(-16))
    st.map('TButton', background=[('active', HOVER), ('disabled', BG)],
           foreground=[('disabled', DIM)], bordercolor=[('disabled', DIM)])
    st.configure('Send.TButton', background=ACC, foreground=BG, bordercolor=ACC, font=F(-16))
    st.map('Send.TButton', background=[('active', SEND_HI), ('disabled', SEND_OFF)])
    st.configure('Stop.TButton', background=TX, foreground=BG, bordercolor=TX, font=F(-16))
    st.map('Stop.TButton', background=[('active', STOP_HI)])
    st.configure('TCheckbutton', background=BG, foreground=FG, indicatorbackground=BG,
                 indicatorforeground=ACC, font=F(-16))
    st.map('TCheckbutton', background=[('active', BG)], indicatorbackground=[('selected', ACC)])
    st.configure('TCombobox', fieldbackground=PANEL, foreground=FG, background=BG,
                 bordercolor=DIM, arrowcolor=ACC, font=F(-16))
    st.map('TCombobox', fieldbackground=[('readonly', PANEL)], foreground=[('readonly', FG)],
           selectbackground=[('readonly', PANEL)], selectforeground=[('readonly', FG)])
    st.configure('TNotebook', background=BG, bordercolor=DIM, tabmargins=(4, 4, 4, 0))
    st.configure('TNotebook.Tab', background=BG, foreground=DIM, bordercolor=DIM,
                 padding=(12, 4), font=F(-16))
    st.map('TNotebook.Tab', background=[('selected', ACC)], foreground=[('selected', BG)])
    st.configure('Treeview', background=BG, fieldbackground=BG, foreground=FG, bordercolor=DIM)
    st.map('Treeview', background=[('selected', ACC)], foreground=[('selected', BG)])
    st.configure('Treeview.Heading', background=PANEL, foreground=ACC)
    root.option_add('*TCombobox*Listbox.background', PANEL)
    root.option_add('*TCombobox*Listbox.foreground', FG)
    root.option_add('*TCombobox*Listbox.selectBackground', ACC)
    root.option_add('*TCombobox*Listbox.selectForeground', BG)
    root.option_add('*TCombobox*Listbox.font', F(-16))
    root.option_add('*TCombobox.font', F(-16))
    root.option_add('*Entry.font', F(-16))
    root.option_add('*Entry.highlightThickness', 1)
    root.option_add('*Entry.highlightBackground', DIM)
    root.option_add('*Entry.highlightColor', ACC)
    root.option_add('*Entry.disabledBackground', BG)
    root.option_add('*Spinbox.highlightThickness', 1)
    root.option_add('*Spinbox.highlightBackground', DIM)
    root.option_add('*Spinbox.font', F(-16))
    root.option_add('*Spinbox.disabledBackground', BG)
    if macos.MAC:                                    # labels with no font of their own: not the Mac system font
        root.option_add('*Label.font', F(-16))
    root.option_add('*Text.highlightBackground', DIM)
    root.option_add('*Spinbox.insertBackground', FG)
    root.option_add('*Scale.font', F(-16))
    root.option_add('*Scale.activeBackground', ACC)
    root.option_add('*Radiobutton.highlightThickness', 0)
    root.option_add('*Checkbutton.highlightThickness', 0)


_OPTS = ('background', 'foreground', 'activebackground', 'activeforeground', 'highlightbackground',
         'highlightcolor', 'insertbackground', 'selectbackground', 'selectforeground', 'selectcolor',
         'disabledforeground', 'disabledbackground', 'readonlybackground', 'troughcolor', 'buttonbackground')
_ITEM_OPTS = ('fill', 'outline', 'activefill')
_TAG_OPTS = ('background', 'foreground')


def tint(img, acc=None):
    """Recolour a one-colour-on-black image (the logo) to the theme accent, in place."""
    try:
        if not hasattr(img, '_zb_src'):
            img._zb_src = img.tk.call(img.name, 'data')       # remember the original amber pixels once
        acc = _hx(acc or ACC)
        rows = []
        for row in img.tk.splitlist(img._zb_src):
            px_ = []
            for c in img.tk.splitlist(row):
                k = int(c[1:3], 16) / 255.0                   # amber logo: red channel = brightness
                px_.append('#%02x%02x%02x' % tuple(round(v * k) for v in acc))
            rows.append('{' + ' '.join(px_) + '}')
        img.put(' '.join(rows))
    except Exception:
        pass


def set_theme(name, root=None):
    """Switch colour theme live: every open widget, canvas item and text tag is repainted, and every
    module that imported the colours gets the new values (so windows opened later match)."""
    global THEME
    name = str(name).upper()
    if name not in THEMES or name == THEME:
        return False
    old, new = THEMES[THEME], THEMES[name]
    remap = {old[k].lower(): new[k] for k in ROLES if old[k].lower() != new[k].lower()}
    g = globals()
    for k in ROLES:
        g[k] = new[k]
    THEME = name
    for mod in list(sys.modules.values()):                    # from ui_theme import FG ... copies
        d = getattr(mod, '__dict__', None)
        if not d or mod is sys.modules.get(__name__):
            continue
        for k, v in list(d.items()):
            if isinstance(v, str) and v.lower() in remap and (k in ROLES or k.isupper()):
                d[k] = remap[v.lower()]
    root = root or tk._default_root
    if root is None:
        return True
    apply_theme(root)
    st = ttk.Style(root)
    done = set()

    def fix_style(name):
        for nm in (name, name + '.Heading'):
            if nm in done:
                continue
            done.add(nm)
            try:
                cur = st.configure(nm) or {}
            except Exception:
                continue
            ch = {o: remap[str(v).lower()] for o, v in cur.items() if str(v).lower() in remap}
            if ch:
                st.configure(nm, **ch)
            for o in ('background', 'foreground'):
                try:
                    m = st.map(nm, o)
                except Exception:
                    continue
                if any(str(v).lower() in remap for *_, v in m):
                    st.map(nm, **{o: [(*sp, remap.get(str(v).lower(), v)) for *sp, v in m]})

    def fix(w):
        if getattr(w, '_zb_fixed', False):                     # draws its own colours (theme picker)
            return
        if isinstance(w, ttk.Widget):
            try:
                sty = str(w.cget('style'))
                if sty:
                    fix_style(sty)
            except Exception:
                pass
        if isinstance(w, ttk.Treeview):
            try:
                for t in w.tk.splitlist(w.tk.call(w, 'tag', 'names')):
                    for o in _TAG_OPTS:
                        v = str(w.tag_configure(t, o)).lower()
                        if v in remap:
                            w.tag_configure(t, **{o: remap[v]})
            except Exception:
                pass
        for o in _OPTS:
            try:
                v = str(w.cget(o)).lower()
            except Exception:
                continue
            if v in remap:
                try:
                    w.configure(**{o: remap[v]})
                except Exception:
                    pass
        if isinstance(w, tk.Canvas):
            for it in w.find_all():
                for o in _ITEM_OPTS:
                    try:
                        v = str(w.itemcget(it, o)).lower()
                    except Exception:
                        continue
                    if v in remap:
                        w.itemconfigure(it, **{o: remap[v]})
        elif isinstance(w, tk.Text):
            for t in w.tag_names():
                for o in _TAG_OPTS:
                    v = str(w.tag_cget(t, o)).lower()
                    if v in remap:
                        w.tag_configure(t, **{o: remap[v]})
        for c in w.winfo_children():
            fix(c)
    fix(root)
    for img in list(_TINTED):
        tint(img)
    return True


_TINTED = []


def themed_image(img):
    """Register a logo image so it follows the theme (tinted now and on every switch)."""
    _TINTED.append(img)
    if THEME != 'AMBER':
        tint(img)
    return img




class Tip:
    """Hover help box (amber on black, DOS style)."""
    def __init__(self, widget, text):
        self.w, self.text, self.top = widget, text, None
        widget.bind('<Enter>', self.show, add='+')
        widget.bind('<Leave>', self.hide, add='+')

    def show(self, _e=None):
        if self.top:
            return
        x = self.w.winfo_rootx() + 10
        y = self.w.winfo_rooty() + self.w.winfo_height() + 4
        self.top = t = tk.Toplevel(self.w)
        t.wm_overrideredirect(True)
        t.wm_geometry(f'+{x}+{y}')
        tk.Label(t, text=self.text, bg=BG, fg=FG, font=F(-16), justify='left', wraplength=420,
                 padx=8, pady=6, highlightthickness=1, highlightbackground=ACC).pack()
        t.update_idletasks()                       # keep the box on screen
        x = min(x, self.w.winfo_screenwidth() - t.winfo_width() - 8)
        y = min(y, self.w.winfo_screenheight() - t.winfo_height() - 8)
        t.wm_geometry(f'+{max(0, x)}+{y}')

    def hide(self, _e=None):
        if self.top:
            self.top.destroy()
            self.top = None


HELP = {
    'rx_wpm': 'Their speed in WPM (words per minute), measured from their signal.',
    'tx_wpm': 'The speed YOU will send at. With "Match their speed" on, it copies theirs.',
    'offset': 'Send this many WPM faster (+) or slower (-) than them. -3 nudges them to slow down.',
    'manual': 'Speed used when "Match their speed" is off, or before we\'ve measured them.',
    'pitch': 'Tone pitch in Hz of the CW signal we\'re decoding. "Auto" finds it for you.',
    'snr': 'How far their signal sits above the background noise (S/N, in dB). Higher = easier copy.',
    'call': 'Their callsign - the station you\'re talking to.',
    'rst_rcvd': 'RST = signal report: Readability 1-5, Strength 1-9, Tone 1-9.\n'
                'This is the report THEY gave YOU. 599 means perfect.',
    'rst_sent': 'The RST report YOU give THEM. Filled in from how strong they are here; change it if you like.\n'
                'R = Readability 1-5, S = Strength 1-9, T = Tone 1-9.',
    'name': 'Their first name (they send it after NAME or OP).',
    'qth': 'QTH = their location (town / state). Comes from "QTH ...".',
    'grid': 'Grid square = map location code, e.g. FN31. Gives distance and beam heading.',
    'cq': 'CQ = "calling anyone". Starts a contact.',
    'answer': 'Answer a station that called CQ: THEIRCALL DE YOURCALL.',
    'report': 'Send your signal report (RST), name and location.',
    '73': '73 = "best regards". Ends the contact politely, with SK (end of contact).',
    'agn': 'AGN? = "say again?". Asks them to repeat.',
    'qrs': 'QRS = Q-code for "send more slowly".',
    'call_btn': 'Send just your callsign twice (to answer a "QRZ?" or break in).',
    'next': 'The reply we suggest for this point in the contact. Edit it if you like, then F1 sends it.',
}


class MacButton(tk.Label):
    """Flat tk.Button stand-in. The native Mac button ignores bg/fg: amber text on a white button."""
    def __init__(self, master=None, command=None, **kw):
        self._command, self._off = command, None
        for k in ('overrelief', 'default', 'repeatdelay', 'repeatinterval'):
            kw.pop(k, None)
        super().__init__(master, **kw)
        self.bind('<Enter>', self._enter)
        self.bind('<Leave>', self._leave)
        self.bind('<ButtonRelease-1>', self._release)

    def _enter(self, _e=None):
        if str(self.cget('state')) != 'disabled':
            self._off = str(self.cget('state'))
            tk.Label.configure(self, state='active')

    def _leave(self, _e=None):
        if self._off is not None:
            if str(self.cget('state')) == 'active':
                tk.Label.configure(self, state=self._off)
            self._off = None

    def _release(self, e):
        if 0 <= e.x < self.winfo_width() and 0 <= e.y < self.winfo_height():
            self.invoke()

    def invoke(self):
        if str(self.cget('state')) != 'disabled' and self._command:
            return self._command()

    def configure(self, cnf=None, **kw):
        if isinstance(cnf, dict):
            kw, cnf = {**cnf, **kw}, None
        if 'command' in kw:
            self._command = kw.pop('command')
            if not kw:
                return None
        return super().configure(cnf, **kw)
    config = configure


class MacMenubutton(MacButton):
    """Same idea for tk.Menubutton: a click drops the menu down underneath."""
    def __init__(self, master=None, menu=None, **kw):
        self._menu = menu
        super().__init__(master, command=self._drop, **kw)

    def _drop(self):
        if self._menu:
            self._menu.tk_popup(self.winfo_rootx(), self.winfo_rooty() + self.winfo_height())

    def configure(self, cnf=None, **kw):
        if isinstance(cnf, dict):
            kw, cnf = {**cnf, **kw}, None
        if 'menu' in kw:
            self._menu = kw.pop('menu')
            if not kw:
                return None
        return super().configure(cnf, **kw)
    config = configure


if macos.MAC:
    tk.Button = MacButton
    tk.Menubutton = MacMenubutton
