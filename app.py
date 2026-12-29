"""ZBM2 CW Tool - decode CW, match the other op's speed, answer for you.
(c) ZBM2 Industries.
"""
import os
import queue
import re
import threading
import time
import tkinter as tk

import numpy as np
from tkinter import ttk, messagebox

import rigcontrol as RC
import qso as Q
import plain as PL
import online as ON
import updater as UPD
from engine import Engine, dev_labels, find_dev, find_dev_like, BAND_CW
from morse_strip import MorseStrip
from alerts import missing_fields_alert, license_block_alert
from endings import Ender
from qcodes import define as qdefine

from config import __version__, RES, load_cfg, save_cfg
from ui_theme import (BG, PANEL, FG, DIM, ACC, RX, TX, UI, F, caps, set_scale, load_fonts, apply_theme,
                      Tip, HELP, HOVER, LOW, THEMES, set_theme, themed_image)
import ui_theme


PROFILES = {
    'usbrig': dict(
        title='My radio has a USB cable built in',
        sub='Yaesu FTX-1, FT-991A, FT-710, FTDX10, Icom IC-7300 / IC-705, Kenwood TS-590...\n'
            'One USB cable carries audio and control. The radio\'s own keyer sends the CW.',
        cfg=dict(cat_backend='hamlib_launch', key_method='rigkeyer', ptt_method='VOX',
                 hamlib_ptt='RIG', audio_in_hint=['FTX', 'USB Audio CODEC'], ptt_lead_ms=50, ptt_tail_ms=50)),
    'rigctld': dict(
        title='I already run rigctld (or use OmniRig)',
        sub='You run Hamlib rigctld for Winlink / WSJT-X / N1MM. We share it if it\'s running,\n'
            'and start it ourselves (with your radio, COM port and baud) if it isn\'t.',
        cfg=dict(cat_backend='hamlib_existing', key_method='rigkeyer', ptt_method='VOX',
                 audio_in_hint=['FTX', 'USB Audio CODEC'], ptt_lead_ms=50, ptt_tail_ms=50)),
    'digirig_hf': dict(
        title='DigiRig + HF radio (FT-857, FT-817/818, FT-891, IC-718...)',
        sub='DigiRig sound card + DigiRig COM port. CW is sent as clean audio tones with the\n'
            'radio in DATA / USB mode. PTT goes through the DigiRig (RTS).',
        cfg=dict(cat_backend='hamlib_launch', key_method='audio', ptt_method='CAT',
                 hamlib_ptt='RTS', digirig=True, ptt_lead_ms=60, ptt_tail_ms=60, tx_drive=40)),
    'digirig_ht': dict(
        title='DigiRig + BTECH UV handheld (UV-5R, UV-25X, UV-50X, GMRS-V2...)',
        sub='No CW mode on an HT - we send tone CW over FM ("MCW"). No CAT needed.\n'
            'PTT goes through the DigiRig (RTS). Use VHF/UHF ham frequencies only.',
        cfg=dict(cat_backend='none', key_method='audio', ptt_method='RTS', digirig=True,
                 ptt_lead_ms=350, ptt_tail_ms=150, tx_drive=30, tone=800, auto_tone=True,
                 min_wpm=5, max_wpm=25)),
    'sdr': dict(
        title='RTL-SDR receiver (uConsole AIO board or any RTL dongle) - receive only',
        sub='No radio needed: the SDR is the receiver. Tune with the BAND list or the frequency box.\n'
            'The app copies and logs; it never transmits. Send with your own radio and key.',
        cfg=dict(cat_backend='none', key_method='rigkeyer', ptt_method='VOX', expert_mode=True,
                 rx_source='sdr')),
    'mic': dict(
        title='No cable - use this computer\'s microphone',
        sub='Set the radio near the PC. The app hears the radio through the mic, types out\n'
            'both sides and logs. YOU send with your own key/paddle (Expert mode).',
        cfg=dict(cat_backend='none', key_method='rigkeyer', ptt_method='VOX', expert_mode=True, mic_mode=True,
                 audio_in_hint=['Microphone', 'Mic', 'Headset', 'Webcam'])),
}


def apply_profile(cfg, key):
    p = dict(PROFILES[key]['cfg'])
    was = cfg.get('profile')
    cfg['profile'] = key
    if key != 'mic' and cfg.get('mic_mode'):        # leaving mic mode: back to the app keying the radio
        cfg['mic_mode'] = cfg['expert_mode'] = False
    if key != 'sdr' and (was == 'sdr' or cfg.get('rx_source') == 'sdr'):   # leaving SDR: radio audio again
        cfg['rx_source'] = 'audio'
        if was == 'sdr':
            cfg['expert_mode'] = False
    hint = p.pop('audio_in_hint', None)
    if p.pop('digirig', False):
        com, snd = RC.find_digirig()
        if com:
            cfg['cat_port'] = cfg['ptt_port'] = cfg['key_port'] = com
        hint = snd
    if hint:
        i, o = find_dev_like(hint, 'input'), find_dev_like(hint, 'output')
        if i:
            cfg['audio_in'] = i
        if o:
            cfg['audio_out'] = o
    cfg.update(p)
    return cfg


class App:
    """The screens. All radio work happens in Engine (engine.py); this class only renders its events."""
    # engine-owned state, exposed for the tabs / dialogs
    tx = property(lambda s: s.eng.tx)
    rig = property(lambda s: s.eng.rig)
    freq = property(lambda s: s.eng.freq)
    mode = property(lambda s: s.eng.mode)
    rig_ok = property(lambda s: s.eng.rig_ok)
    rig_err = property(lambda s: s.eng.rig_err)
    decoder = property(lambda s: s.eng.decoder)
    fs = property(lambda s: s.eng.fs)
    qso = property(lambda s: s.eng.qso)
    gt = property(lambda s: s.eng.gt)
    ender = property(lambda s: s.eng.ender)
    earcons = property(lambda s: s.eng.earcons)
    rec = property(lambda s: s.eng.rec)
    data_dir = property(lambda s: s.eng.data_dir)
    lotw_conf = property(lambda s: s.eng.lotw_conf)
    tx_owner = property(lambda s: s.eng.tx_owner)

    def __init__(self, root, splash=None):
        self.root = root
        self.cfg = load_cfg()
        self.ui_q = queue.Queue()
        self.eng = Engine(self.cfg, lambda k, v=None: self.ui_q.put((k, v)))
        self.suggest_dirty = False
        self.last_gt_msg = ''
        self.user_edit = set()          # side-panel fields the operator typed in
        self.alert = None
        self.alert_codes = set()
        self.tabs = {}
        self.tab_frames = {}
        self.current_tab_cached = 'qso'
        self.skim_rows = []
        self._pending = None                 # finished-but-not-logged contact
        self._logged_keys = set()
        self.visited = set()                 # (call, band) tuned from SPOTS this session

        self._build_ui()
        if splash:
            splash()
        self.eng.start()
        self._sync_engine_vars()
        self.root.after(30, self._poll)
        if self.cfg.get('update_check', True):
            self.root.after(6000, lambda: self.check_updates(quiet=True))
        if not self.cfg.get('setup_done'):
            self.root.after(400, lambda: SetupWizard(self))
        self.root.after(1500, self._whats_new_check)
        self.root.after(6000, self._offer_mic_mode)
        self.root.after(2000, self._field_start)
        self.root.after(1000, self._control_start)

    # ================= UI =================
    def _build_ui(self):
        r = self.root
        r.title(f'ZBM2 CW Tool {__version__}')
        r.configure(bg=BG)
        # compact layout for small screens (uConsole 1280x720, netbooks): cfg layout = auto | compact | full
        lay = self.cfg.get('layout', 'auto')
        self.compact = lay == 'compact' or (lay == 'auto' and r.winfo_screenheight() <= 800)
        C = self.compact
        if C:
            r.geometry(f'{min(1280, r.winfo_screenwidth())}x{min(720, r.winfo_screenheight()) - 40}+0+0')
            r.minsize(800, 480)
            try:
                r.attributes('-zoomed', True)          # X11: fill the screen
            except tk.TclError:
                pass
        else:
            sw, sh = r.winfo_screenwidth(), r.winfo_screenheight()
            r.geometry(f'{min(1720, sw)}x{min(900, sh - 80)}')
            r.minsize(1150, 700)
        try:
            self._icon = tk.PhotoImage(file=os.path.join(RES, 'icon.png'))
            r.iconphoto(True, self._icon)
            if os.name == 'nt':
                r.iconbitmap(os.path.join(RES, 'icon.ico'))
        except tk.TclError:
            pass

        # everything scales with the window: base design size -> 1.0, bigger window -> bigger text
        self._base_wh = (1280, 680) if C else (1720, 720)
        try:
            self._text_mult = float(self.cfg.get('text_size', 1.0))
        except (TypeError, ValueError):
            self._text_mult = 1.0
        set_scale(self._text_mult)
        apply_theme(r)
        self._k = __import__('ui_theme').SCALE                   # spectrum drawing scale
        r.bind('<Configure>', self._on_resize, add='+')

        # --- header ---
        hdr = tk.Frame(r, bg=BG)
        hdr.pack(fill='x', padx=10, pady=(4, 2) if C else (8, 4))
        if C:
            ttk.Style().configure('Big.TLabel', font=F(-30))
        try:
            self._logo = themed_image(tk.PhotoImage(file=os.path.join(RES, 'logo_small.png' if C else 'logo.png')))
            tk.Label(hdr, image=self._logo, bg=BG).pack(side='left')
        except tk.TclError:
            pass
        stats = tk.Frame(hdr, bg=BG)
        stats.pack(side='right', anchor='n')
        self._stats_frame = stats
        fr0 = tk.Frame(stats, bg=BG)
        fr0.grid(row=0, column=0, columnspan=3, sticky='e')
        self.v_band = tk.StringVar(value=Q.band_for(self.cfg.get('freq', 0)) or 'BAND')
        self.cb_band = ttk.Combobox(fr0, textvariable=self.v_band, values=list(BAND_CW), width=5,
                                    state='readonly')
        self.cb_band.pack(side='left', padx=(0, 4))
        self.cb_band.bind('<<ComboboxSelected>>', lambda e: self._qsy_band(self.v_band.get().split()[0]))
        Tip(self.cb_band, 'Change band (CAT). Puts you at the bottom of your license class\'s CW privileges '
                          'on that band (1 kHz in). The number is stations active there right now.')
        b_tune = ttk.Button(fr0, text='TUNE', width=5, command=self._tune)
        b_tune.pack(side='left', padx=(0, 4))
        b_spots = ttk.Button(fr0, text='SPOTS', width=6, command=lambda: self.single('spots', lambda: SpotsWindow(self)))
        b_spots.pack(side='left', padx=(0, 4))
        b_open = ttk.Button(fr0, text='CLEAR FREQ', command=self.find_open_freq)
        b_open.pack(side='left', padx=(0, 8))
        self.lbl_bat = tk.Label(fr0, text='', bg=BG, fg=FG, font=F(-16))
        self.lbl_bat.pack(side='left', padx=(0, 6))
        Tip(self.lbl_bat, 'Battery. LOW POWER = battery saver: the neural decoder and the pileup skimmer '
                          'pause and the spectrum updates slower. Rig Setup > Sounds & Chat: Low power.')
        Tip(b_open, 'Find a clear spot to call CQ on this band: inside your privileges, away from every '
                    'station the Reverse Beacon Network heard in the last 10 minutes and from the usual '
                    'QRP / club frequencies. It tunes there and puts "QRL?" in NEXT - listen and ask first.')
        Tip(b_spots, 'Who is on CW right now (Reverse Beacon Network skimmers). Double-click one to tune to it. '
                     'The numbers in the BAND list are stations heard in the last 10 minutes near you.')
        Tip(b_tune, "Start the radio's antenna tuner (built-in or external ATU) by CAT. Radios without a "
                    'CAT tuner command can send a short carrier for an automatic tuner (LDG etc.).')
        self._build_cond(stats)
        self.lbl_rig = ttk.Label(stats, text='rig: --', style='Dim.TLabel')
        self.lbl_rig.grid(row=1, column=0, columnspan=3, sticky='e')
        ttk.Button(stats, text='Setup Wizard', command=lambda: SetupWizard(self)).grid(row=2, column=0, padx=2, pady=2)
        ttk.Button(stats, text='Set rig mode', command=self.set_cw_mode).grid(row=2, column=1, padx=2, pady=2)
        ttk.Button(stats, text='Rig Setup', command=self.open_settings).grid(row=2, column=2, padx=2, pady=2)
        self.btn_help = ttk.Button(stats, text='HELP', command=lambda: self.single('help', lambda: HelpWindow(self.root, self)))
        self.btn_help.grid(row=2, column=3, padx=2, pady=2)
        self.cfg['emergency'] = False                  # never carried over from a previous run
        self.btn_emerg = ttk.Button(stats, text='EMERGENCY', style='Stop.TButton', command=self._toggle_emergency)
        self.btn_emerg.grid(row=2, column=4, padx=2, pady=2)
        Tip(self.btn_emerg, 'Emergency mode: lifts the callsign and license-guard blocks so anyone can send for '
                            'help (FCC 97.403 / 97.405 - immediate safety of life or property, when normal '
                            'communication is not available). Off again with one click, and on every restart.')
        tframe = tk.Frame(hdr, bg=BG)
        tframe.pack(side='left', padx=10)
        fcen = tk.Frame(hdr, bg=BG)
        fcen.pack(side='left', fill='both', expand=True)
        self.lbl_freq = tk.Label(fcen, text='--.---.--', bg=BG, fg=ACC, font=(UI, -48), bd=0, padx=0, pady=0,
                                 cursor='sb_h_double_arrow')
        self.lbl_freq.place(relx=0.5, rely=0.4, anchor='center')    # placed: never pushes the header taller
        fcen.bind('<Configure>', self._fit_freq)
        Tip(self.lbl_freq, 'Radio frequency (MHz.kHz.Hz), read by CAT.\nTUNE FROM HERE: roll the mouse wheel '
                           '(hold Shift for 1 kHz steps), use the arrow buttons below, or click the number and '
                           'type a frequency. Keys: Ctrl+Left/Right and Ctrl+Up/Down.')
        # manual tuning for remote operators (no VFO knob in reach)
        tb = tk.Frame(fcen, bg=BG)
        tb.place(relx=0.5, rely=1.0, anchor='s')
        steps = (('-1k', -1000), ('-100', -100), ('+100', 100), ('+1k', 1000)) if C else \
            (('-1k', -1000), ('-100', -100), ('-10', -10), ('+10', 10), ('+100', 100), ('+1k', 1000))
        for txt, d in steps:
            b = tk.Button(tb, text=txt, command=lambda dd=d: self.tune_by(dd), bg=BG, fg=FG, activebackground=ACC,
                          activeforeground=BG, relief='solid', bd=1, font=F(-16), padx=4, pady=0, cursor='hand2')
            b.pack(side='left', padx=1)
            Tip(b, f'Tune the radio {"up" if d > 0 else "down"} {abs(d)} Hz')
        self.lbl_freq.bind('<MouseWheel>', self._freq_wheel)
        self.lbl_freq.bind('<Shift-MouseWheel>', lambda e: self._freq_wheel(e, 1000))
        self.lbl_freq.bind('<Button-4>', lambda e: self.tune_by(100))        # X11 wheel
        self.lbl_freq.bind('<Button-5>', lambda e: self.tune_by(-100))
        self.lbl_freq.bind('<Shift-Button-4>', lambda e: self.tune_by(1000))
        self.lbl_freq.bind('<Shift-Button-5>', lambda e: self.tune_by(-1000))
        self.lbl_freq.bind('<Button-1>', lambda e: self._freq_entry())
        r.bind('<Control-Left>', lambda e: self.tune_by(-100))
        r.bind('<Control-Right>', lambda e: self.tune_by(100))
        r.bind('<Control-Down>', lambda e: self.tune_by(-1000))
        r.bind('<Control-Up>', lambda e: self.tune_by(1000))
        tk.Label(tframe, text=' ZBM2 CW TOOL ', bg=ACC, fg=BG, font=F(-18 if C else -32)).pack(
            anchor='w', pady=(2, 2) if C else (4, 6))
        self.lbl_station = tk.Label(tframe, bg=BG, fg=DIM, font=F(-13 if C else -16), justify='left',
                                    wraplength=300 if C else 520)
        self.lbl_station.pack(anchor='w')
        self.btn_update = tk.Button(tframe, text='', bg=ACC, fg=BG, activebackground=FG, relief='flat',
                                    font=F(-13 if C else -16), cursor='hand2', command=self._update_click)
        self._update_rel = None

        # --- RX meter strip ---
        meter = self._meter = tk.Frame(r, bg=PANEL)
        meter.pack(fill='x', padx=10, pady=2 if C else 4)
        self.v_sidetone = tk.BooleanVar(value=self.cfg['sidetone'])
        self.v_plain_cb = tk.BooleanVar(value=self.cfg.get('plain_english', True))
        vt = tk.Frame(self._stats_frame, bg=BG)
        vt.grid(row=3, column=0, columnspan=3, sticky='e')
        ttk.Checkbutton(vt, text='Plain English', variable=self.v_plain_cb,
                        command=self._toggle_plain).pack(side='left', padx=6)
        ttk.Checkbutton(vt, text='Sidetone', variable=self.v_sidetone, command=self._save_quick).pack(side='left')
        self.v_guard = tk.BooleanVar(value=self.cfg.get('license_guard', True))
        gcb = ttk.Checkbutton(vt, text='License guard', variable=self.v_guard, command=self._guard_toggled)
        gcb.pack(side='left', padx=(10, 0))
        Tip(gcb, 'ON: the app refuses to transmit outside your license class\'s CW band segments (when it can '
                 'read the radio\'s frequency). OFF: you are responsible for staying in your privileges.')
        self.lbl_guard = tk.Label(vt, text='', bg=TX, fg=BG, font=F(-14), padx=4)
        self._guard_toggled(save=False)
        self.v_sim = tk.BooleanVar(value=False)
        self.sim_badge = tk.Label(vt, text=' SIM ', bg=BG, fg=DIM, font=F(-16), cursor='hand2', padx=4)
        self.sim_badge.pack(side='left', padx=(10, 0))
        self.sim_badge.bind('<Button-1>', lambda e: self.set_sim(not self.v_sim.get()))
        Tip(self.sim_badge, 'SIMULATOR: practice stations answer you through your speakers - nothing goes on the '
                            'air. Works in every tab. Set it up in PRACTICE > Practice QSO.')
        l_rx = tk.Label(meter, text='THEM' if C else 'THEIR SPEED', bg=PANEL, fg=DIM, font=F(-16))
        l_rx.pack(side='left', padx=(10, 4))
        Tip(l_rx, HELP['rx_wpm'])
        self.lbl_rxwpm = tk.Label(meter, text='--', bg=PANEL, fg=RX, font=F(-22 if C else -32), width=4)
        self.lbl_rxwpm.pack(side='left')
        l_tx = tk.Label(meter, text='YOU' if C else 'YOUR SPEED', bg=PANEL, fg=DIM, font=F(-16))
        l_tx.pack(side='left', padx=(8 if C else 16, 4))
        Tip(l_tx, HELP['tx_wpm'])
        self.lbl_txwpm = tk.Label(meter, text='--', bg=PANEL, fg=TX, font=F(-22 if C else -32), width=4)
        self.lbl_txwpm.pack(side='left')
        self.v_match = tk.BooleanVar(value=self.cfg['match_wpm'])
        ttk.Checkbutton(meter, text='Match' if C else 'Match their speed', variable=self.v_match,
                        command=self._match_toggled).pack(side='left', padx=4 if C else 8)
        l_off = tk.Label(meter, text='+/-', bg=PANEL, fg=DIM, font=F(-16))
        l_off.pack(side='left')
        Tip(l_off, HELP['offset'])
        self.v_off = tk.IntVar(value=self.cfg['wpm_offset'])
        tk.Spinbox(meter, from_=-15, to=10, width=4, textvariable=self.v_off, command=self._save_quick,
                   bg=PANEL, fg=FG, buttonbackground=BG, relief='flat').pack(side='left', padx=(2, 8))
        l_man = tk.Label(meter, text='WPM' if C else 'fixed WPM', bg=PANEL, fg=DIM, font=F(-16))
        l_man.pack(side='left')
        Tip(l_man, HELP['manual'])
        self.v_manual = tk.IntVar(value=self.cfg['manual_wpm'])
        self.sp_manual = tk.Spinbox(meter, from_=5, to=50, width=4, textvariable=self.v_manual,
                                    command=self._manual_wpm_set, bg=PANEL, fg=FG, buttonbackground=BG,
                                    relief='flat', disabledbackground=BG, disabledforeground=DIM)
        self.sp_manual.pack(side='left', padx=(2, 4 if C else 12))
        for ev in ('<Return>', '<FocusOut>', '<KeyRelease>'):
            self.sp_manual.bind(ev, lambda e: self._manual_wpm_set(typed=True))

        # TURBO: computer-to-computer contacts can go faster than "match their speed"
        self.v_turbo = tk.BooleanVar(value=self.cfg.get('turbo', False))
        tb = ttk.Checkbutton(meter, text='TURBO', variable=self.v_turbo, command=self._save_quick)
        tb.pack(side='left', padx=(4 if C else 12, 2))
        Tip(tb, 'For program-to-program contacts: send at the TURBO speed instead of matching theirs. '
                'We suggest it when their timing looks machine-perfect (QRQ = "send faster").')
        self.v_turbo_wpm = tk.IntVar(value=self.cfg.get('turbo_wpm', 35))
        tk.Spinbox(meter, from_=20, to=60, width=3, textvariable=self.v_turbo_wpm, command=self._save_quick,
                   bg=PANEL, fg=FG, buttonbackground=BG, relief='flat').pack(side='left')
        self.snr_canvas = tk.Canvas(meter, width=60 if C else 120, height=18, bg=BG, highlightthickness=0)
        self.snr_canvas.pack(side='left', padx=4 if C else 10)
        Tip(self.snr_canvas, HELP['snr'])
        self.lbl_snr = tk.Label(meter, text='', bg=PANEL, fg=DIM, width=7 if C else 11)
        self.lbl_snr.pack(side='left')
        self.lbl_conf = tk.Label(meter, text='COPY: --', bg=PANEL, fg=DIM, font=F(-16), width=10 if C else 12)
        self.lbl_conf.pack(side='left', padx=(6, 0))
        Tip(self.lbl_conf, 'How well we are copying them: GOOD / SHAKY / LOST. Based on signal-to-noise '
                           'and how many characters we could not read.')
        self.v_pwr = tk.IntVar(value=int(self.cfg.get('power_w', 0) or 0))
        self.sp_pwr = tk.Spinbox(meter, from_=1, to=max(1, int(self.cfg.get('max_power_w', 100))), increment=5,
                                 width=4, textvariable=self.v_pwr, command=self._power_changed, bg=PANEL, fg=FG,
                                 buttonbackground=BG, relief='flat', font=F(-20), state='disabled')
        self.sp_pwr.bind('<Return>', lambda e: self._power_changed())
        l_pw = tk.Label(meter, text='PWR' if C else 'POWER', bg=PANEL, fg=DIM, font=F(-16))
        on = bool(self.cfg.get('listen_on'))
        self.btn_mute = tk.Button(meter, text='ON' if on else 'MUTED', bg=RX if on else TX, fg=BG,
                                  activebackground=ACC, relief='flat', bd=0, font=F(-16), cursor='hand2',
                                  command=self.toggle_mute, padx=8)
        self.btn_mute.pack(side='right', padx=(4, 10))
        self.sc_af = ttk.Scale(meter, from_=0, to=100, orient='horizontal', length=70 if C else 110,
                               command=lambda _v: self._listen_moved())
        self._listen_quiet = True                    # setting the slider must not switch listening on
        self.sc_af.set(self.cfg.get('listen_vol', 70))
        self.sc_af.pack(side='right')
        l_af = tk.Label(meter, text='HEAR' if C else 'HEAR RADIO', bg=PANEL, fg=DIM, font=F(-16))
        l_af.pack(side='right', padx=(10, 4))
        tk.Label(meter, text='W', bg=PANEL, fg=DIM, font=F(-16)).pack(side='right', padx=(2, 6))
        self.sp_pwr.pack(side='right')
        l_pw.pack(side='right', padx=(10, 4))
        for w_ in (l_pw, self.sp_pwr):
            Tip(w_, "Transmit power in watts, set on the radio by CAT (works from a remote PC). Type a number and "
                    "press Enter, or use the arrows. Set the radio's maximum in Rig Setup > Radio / CAT.")
        for w_ in (l_af, self.sc_af, self.btn_mute):
            Tip(w_, "Play the radio's audio through this computer's speakers - and, over Remote Desktop / "
                    "AnyDesk / Chrome Remote Desktop, on the computer you're sitting at. Slider = volume, "
                    'button = mute. Pick the speakers in Rig Setup > Audio. Decoding is never affected.')
        self.root.after(500, lambda: setattr(self, '_listen_quiet', False))
        self.rx_conds = {}
        self.lbl_rxcond = tk.Label(meter, text='', bg=PANEL, fg=ACC, font=F(-16), width=8, anchor='w')
        self.lbl_rxcond.pack(side='left', padx=(6, 0))
        Tip(self.lbl_rxcond, 'Band trouble on their signal right now: QRM = another station on top, '
                             'QRN = static, QSB = fading. NEXT already holds a polite "please repeat".')

        # --- main area: spectrum + alert banner (shared) + tabs ---
        main = tk.Frame(r, bg=BG)
        main.pack(fill='both', expand=True, padx=10, pady=2 if C else 4)
        specf = tk.Frame(main, bg=PANEL)
        specf.pack(fill='x', pady=(0, 3 if C else 6))
        self.spec = tk.Canvas(specf, height=int((58 if C else 80) * self._k), bg='#000000', highlightthickness=0, cursor='crosshair')
        self.spec.pack(side='left', fill='x', expand=True)
        self.spec.bind('<Button-1>', self._spec_click)
        self.spec.bind('<Double-Button-1>', self._spec_zero_beat)
        lv = tk.Frame(specf, bg=PANEL)
        lv.pack(side='left', fill='y', padx=6)
        tk.Label(lv, text='SPAN', bg=PANEL, fg=DIM, font=F(-16)).pack()
        self.v_span = tk.StringVar(value=str(self.cfg.get('spec_span', 600)))
        sp = ttk.Combobox(lv, textvariable=self.v_span, values=['300', '600', '1000', '1500'],
                          width=5, state='readonly')
        sp.pack(pady=(0, 4))
        sp.bind('<<ComboboxSelected>>', lambda e: (setattr(self, '_spec_w', None), self._save_quick()))
        l_p = tk.Label(lv, text='TONE Hz', bg=PANEL, fg=DIM, font=F(-16))
        l_p.pack()
        Tip(l_p, HELP['pitch'])
        self.v_tone = tk.IntVar(value=int(self.cfg['tone']))
        tf = tk.Frame(lv, bg=PANEL)
        tf.pack()
        tk.Spinbox(tf, from_=300, to=1200, increment=10, width=4, textvariable=self.v_tone,
                   command=self._tone_changed, bg=PANEL, fg=FG, buttonbackground=BG, relief='flat').pack(side='left')
        self.v_auto = tk.BooleanVar(value=self.cfg['auto_tone'])
        ttk.Checkbutton(tf, text='A', variable=self.v_auto, command=self._auto_toggled).pack(side='left')
        tk.Label(lv, text='RX level', bg=PANEL, fg=DIM, font=F(-16)).pack()
        self.lvl = tk.Canvas(lv, width=60, height=10, bg='#000000', highlightthickness=0)
        self.lvl.pack()
        gf = tk.Frame(lv, bg=PANEL)             # level readout + software gain share one row
        gf.pack()
        self.lbl_lvl = tk.Label(gf, text='', bg=PANEL, fg=DIM, font=F(-16), width=6)
        if C:   # two short rows instead of a tall column: SPAN / TONE / A  and  level / gain
            rows = list(lv.pack_slaves())
            for w_ in rows:
                w_.pack_forget()
            for i, w_ in enumerate(rows[:4]):
                w_.grid(row=0, column=i, padx=2)
            for i, w_ in enumerate(rows[4:]):
                w_.grid(row=1, column=i, padx=2, columnspan=2 if i == 2 else 1)
        self.lbl_lvl.pack(side='left')
        tk.Label(gf, text='+', bg=PANEL, fg=DIM, font=F(-14)).pack(side='left')
        self.v_rxgain = tk.IntVar(value=int(self.cfg.get('rx_gain_db', 0)))
        sg = tk.Spinbox(gf, from_=0, to=40, increment=3, width=3, textvariable=self.v_rxgain,
                        command=self._rxgain_changed, bg=PANEL, fg=FG, buttonbackground=BG, relief='flat')
        sg.pack(side='left')
        sg.bind('<Return>', lambda e: self._rxgain_changed())
        sg.bind('<FocusOut>', lambda e: self._rxgain_changed())
        Tip(sg, 'Software RX boost in dB, for radios whose USB audio is too quiet. '
                'Raise it until the RX level reads about -20 dB. Too much shows CLIP!')
        self.flash = tk.Label(specf, text='', bg=ACC, fg=BG, font=F(-32), padx=14)
        self.morse = MorseStrip(self.root, self.spec, C)
        self.morse.place()
        # DOS alert banner (hidden until something happens)
        self.banner = tk.Frame(main, bg=ACC, highlightthickness=2, highlightbackground=ACC)
        self.b_head = tk.Label(self.banner, text='', bg=ACC, fg=BG, font=F(-18 if C else -24), anchor='w', padx=8)
        self.b_head.pack(fill='x')
        self.b_def = tk.Label(self.banner, text='', bg=BG, fg=FG, font=F(-16), anchor='w', padx=8,
                              justify='left', wraplength=1100)
        self.b_def.pack(fill='x')
        self.b_plain = tk.Label(self.banner, text='', bg=BG, fg=ACC, font=F(-16), anchor='w', padx=8,
                                justify='left', wraplength=1100)
        self.b_plain.pack(fill='x')
        self.b_head.bind('<Button-1>', lambda e: self.clear_banner())
        self.nb = ttk.Notebook(main)
        self.nb.pack(fill='both', expand=True)
        self.nb.bind('<<NotebookTabChanged>>', lambda e: self._tab_changed())
        qso_tab = tk.Frame(self.nb, bg=BG)
        self.nb.add(qso_tab, text=' QSO ')
        right = self._right = tk.Frame(qso_tab, bg=BG)
        right.pack(side='right', fill='y', padx=(10, 0), pady=(6, 0))
        left = tk.Frame(qso_tab, bg=BG)
        left.pack(side='left', fill='both', expand=True, pady=(6, 0))
        self.specf, self.main_area = specf, main

        cb = self._heard_box = tk.Frame(left, bg=BG, highlightthickness=1, highlightbackground=DIM)
        cb.pack(fill='x', pady=(0, 4))
        self.lbl_heard = tk.Label(cb, text='', bg=BG, fg=RX, font=F(-22 if C else -30), anchor='w', padx=8)
        self.lbl_heard.pack(side='left')
        Tip(self.lbl_heard, 'The station the decoder is locked on: callsign (once copied in full), '
                            'its tone and speed.')
        lc = tk.Label(cb, text='ON FREQ>', bg=BG, fg=DIM, font=F(-16))
        lc.pack(side='left', padx=(12, 0))
        Tip(lc, 'Every station we can hear right now, decoded at the same time (pileup mode). '
                'Click one to work them - the main decoder locks onto their signal.')
        self.callers = tk.Frame(cb, bg=BG)
        self.callers.pack(side='left', fill='x')
        self._caller_keys = None
        self.txt = tk.Text(left, bg='#000000', fg=RX, highlightthickness=2, highlightbackground=DIM,
                           highlightcolor=ACC, selectbackground=ACC, selectforeground=BG, insertbackground=FG, wrap='word',
                           font=F(-20 if C else -24), relief='flat', padx=8, pady=6 if not C else 3,
                           height=3 if C else 6)
        self.engf = tk.Frame(left, bg=BG)
        hdr_e = tk.Frame(self.engf, bg=BG)
        hdr_e.pack(fill='x')
        tk.Label(hdr_e, text=' PLAIN ENGLISH ', bg=ACC, fg=BG, font=F(-16)).pack(side='left')
        tk.Label(hdr_e, text='  what the shorthand means', bg=BG, fg=DIM, font=F(-16)).pack(side='left')
        self.ptxt = tk.Text(self.engf, bg='#000000', fg=FG, wrap='word', font=F(-16), relief='flat',
                           height=2 if C else 5, padx=8, pady=4, highlightthickness=1, highlightbackground=DIM)
        self.ptxt.pack(fill='both', expand=True)
        self.ptxt.tag_configure('them', foreground=RX)
        self.ptxt.tag_configure('me', foreground=TX)
        self.ptxt.tag_configure('live', foreground=DIM)
        self.ptxt.bind('<Key>', lambda e: 'break')
        self.rx_seg = ''
        self.v_plain = tk.BooleanVar(value=self.cfg.get('plain_english', True))
        self._left = left
        self.txt.tag_configure('tx', foreground=TX)
        self.txt.tag_configure('sys', foreground=DIM, font=F(-16))
        self.txt.bind('<Key>', lambda e: 'break' if e.keysym not in ('c', 'C') or not (e.state & 4) else None)

        # suggestion + send
        sug = self._sug = tk.Frame(left, bg=PANEL)
        l_next = tk.Label(sug, text='NEXT>', bg=PANEL, fg=ACC, font=F(-16))
        l_next.pack(side='left', padx=8)
        Tip(l_next, HELP['next'])
        self.v_sug = caps(tk.StringVar())
        self.ent_sug = tk.Entry(sug, textvariable=self.v_sug, bg='#000000', fg=FG, insertbackground=FG,
                                font=F(-16), relief='flat')
        self.ent_sug.pack(side='left', fill='x', expand=True, ipady=6, padx=4, pady=6)
        self.ent_sug.bind('<Key>', lambda e: setattr(self, 'suggest_dirty', True))
        self.ent_sug.bind('<Return>', lambda e: self.send_suggested())
        ttk.Button(sug, text='SEND  F1', style='Send.TButton', command=self.send_suggested).pack(side='left', padx=4)
        ttk.Button(sug, text='STOP  Esc', style='Stop.TButton', command=self.stop_tx).pack(side='left', padx=(0, 6))

        self.lbl_means = tk.Label(left, text='', bg=BG, fg=DIM, font=F(-16), anchor='w',
                                  justify='left', wraplength=1000)
        self.v_sug.trace_add('write', lambda *_: self._update_means())
        macros = tk.Frame(left, bg=BG)
        for i, (lbl, kind, hk) in enumerate([('CQ call all', 'cq', 'cq'), ('Answer', 'answer', 'answer'),
                                             ('Report RST', 'report', 'report'), ('73 bye', '73', '73'),
                                             ('AGN? repeat', 'agn', 'agn'), ('QRS slower', 'qrs', 'qrs'),
                                             ('My call', 'call', 'call_btn')]):
            k = tk.Label(macros, text=f'F{i + 2}', bg=BG, fg=FG, font=F(-16), padx=2)
            v = tk.Label(macros, text=lbl, bg=ACC, fg=BG, font=F(-16), padx=4, cursor='hand2')
            Tip(v, HELP[hk])
            k.pack(side='left')
            v.pack(side='left', padx=(0, 6))
            for wdg in (k, v):
                wdg.bind('<Button-1>', lambda e, kk=kind: self.send_macro(kk))
            v.bind('<Enter>', lambda e, w=v: w.config(bg=FG), add='+')
            v.bind('<Leave>', lambda e, w=v: w.config(bg=ACC), add='+')
            self.root.bind(f'<F{i + 2}>', lambda e, kk=kind: self.send_macro(kk))
            self.root.bind(f'<Control-Key-{i + 2}>', lambda e, kk=kind: self.send_macro(kk))   # no-F-key keyboards
        free = tk.Frame(left, bg=BG)
        tk.Label(free, text='TYPE+ENTER>', bg=BG, fg=DIM, font=F(-16)).pack(side='left')
        self.v_free = caps(tk.StringVar())
        e = tk.Entry(free, textvariable=self.v_free, bg=PANEL, fg=FG, insertbackground=FG,
                     font=F(-16), relief='flat')
        e.pack(side='left', fill='x', expand=True, padx=6, ipady=4)
        e.bind('<Return>', lambda ev: self._send_free())
        e.bind('<Shift-Return>', lambda ev: (self._send_free(keep_over=True), 'break')[1])
        e.bind('<KeyRelease>', lambda ev: self._preview_free(), add='+')
        Tip(e, 'Type what you want to say in plain CW shorthand. Enter sends it and adds the right '
               'ending (K / KN / BK / SK) and your callsign when needed. Shift+Enter keeps your turn going.')
        # bottom rows first (side=bottom), so a short window squeezes the copy pane, not the controls
        free.pack(side='bottom', fill='x')
        macros.pack(side='bottom', fill='x', pady=2 if C else 4)
        self.lbl_means.pack(side='bottom', fill='x')
        sug.pack(side='bottom', fill='x', pady=(3 if C else 6, 0))
        if self.v_plain.get():
            self.engf.pack(side='bottom', fill='both', expand=True, pady=(3 if C else 6, 0))
        self.txt.pack(fill='both', expand=True)

        # --- right panel: the other station ---
        tk.Label(right, text=' THEM ', bg=ACC, fg=BG, font=F(-16)).pack(anchor='w', pady=(0, 4))
        self.fields = {}
        short = {'call': 'Call', 'rst_rcvd': 'RST rcvd', 'rst_sent': 'RST sent', 'name': 'Name',
                 'qth': 'QTH', 'grid': 'Grid'}
        if C:                                   # label beside the field: half the height
            fgrid = tk.Frame(right, bg=BG)
            fgrid.pack(fill='x')
            fgrid.columnconfigure(1, weight=1)
        for row, (key, lbl) in enumerate([('call', 'Their callsign'), ('rst_rcvd', 'Your report from them (RST)'),
                                          ('rst_sent', 'Your report for them (RST)'), ('name', 'Their name'),
                                          ('qth', 'Their location (QTH)'), ('grid', 'Grid square (map)')]):
            host = fgrid if C else right
            lab = tk.Label(host, text=short[key] if C else lbl + ' [?]', bg=BG, fg=DIM, font=F(-16),
                           cursor='question_arrow', anchor='w')
            Tip(lab, HELP[key])
            v = caps(tk.StringVar())
            ent = tk.Entry(host, textvariable=v, bg=PANEL, fg=FG, insertbackground=FG,
                           font=F((-20 if C else -24) if key == 'call' else -16), relief='flat',
                           width=12 if C else 18)
            if C:
                lab.grid(row=row, column=0, sticky='w', padx=(0, 4), pady=1)
                ent.grid(row=row, column=1, sticky='ew', pady=1)
            else:
                lab.pack(anchor='w', pady=(2, 0))
                ent.pack(fill='x', ipady=0)
            if key == 'call':                   # country straight from the callsign (offline, cty.dat)
                self.lbl_country = tk.Label(host, text='', bg=BG, fg=ACC, font=F(-18), anchor='w')
                if C:
                    self.lbl_country.grid(row=row, column=2, sticky='w', padx=(4, 0))
                else:
                    self.lbl_country.pack(fill='x')
                Tip(self.lbl_country, 'Their country (DXCC entity), worked out from the callsign. '
                                      'Portable calls count where they are: DL/W1AW = Germany, W1AW/KH6 = Hawaii.')
            ent.bind('<KeyRelease>', lambda ev, k=key: self.user_edit.add(k))
            ent.bind('<FocusOut>', lambda ev, k=key: self._field_edited(k))
            ent.bind('<Return>', lambda ev, k=key: self._field_edited(k))
            self.fields[key] = v
        self.lbl_dist = tk.Label(right, text='', bg=BG, fg=FG, font=F(-16), justify='left', wraplength=230)
        self.lbl_dist.pack(anchor='w', pady=(2 if C else 8, 0))
        self.lbl_wkd = tk.Label(right, text='', bg=BG, fg=ACC, font=F(-16), justify='left', wraplength=230)
        self.lbl_wkd.pack(anchor='w')
        self.lbl_state = tk.Label(right, text='', bg=BG, fg=DIM, font=F(-16))
        self.lbl_state.pack(anchor='w', pady=(2 if C else 8, 0))
        bb = self._qso_btns = tk.Frame(right, bg=BG)
        bb.pack(fill='x', pady=3 if C else 6)
        per_row = 4 if C else 2
        for i, (t_, cmd) in enumerate((('LOG' if C else 'LOG ^L', self.log_qso),
                                       ('NEW' if C else 'NEW ^N', self.new_qso),
                                       ('CLEAR', self._clear_all),
                                       ('AUDIO' if C else 'SAVE AUDIO', lambda: self.save_audio(self.qso.call)))):
            b_ = ttk.Button(bb, text=t_, command=cmd, width=5 if C else None)
            b_.grid(row=i // per_row, column=i % per_row, sticky='ew', padx=1, pady=1)
        for col in range(per_row):
            bb.columnconfigure(col, weight=1)

        self.lbl_lookup = tk.Label(right, text='', bg=BG, fg=DIM, font=F(-16), justify='left', wraplength=230)
        self.lbl_lookup.pack(anchor='w', pady=(6, 0))

        # other tabs are built the first time they're opened (faster start-up)
        for name, title in (('chat', ' CHAT '), ('contest', ' CONTEST '), ('practice', ' PRACTICE '),
                            ('log', ' LOG ')):
            self.tab_frames[name] = self._add_tab(title)
        self.txt.bind('<Button-1>', self._define_click, add='+')
        self.txt.tag_configure('alert', foreground=BG, background=ACC)
        self.txt.tag_configure('alert_block', foreground=BG, background=TX)

        self.status = tk.Label(r, text='', bg=ACC, fg=BG, anchor='w', font=F(-16), padx=6)
        self.status.pack(fill='x', side='bottom', before=main)

        r.bind('<F1>', lambda e: self._f1())
        r.bind('<Control-Key-1>', lambda e: self._f1())
        r.bind('<Escape>', lambda e: self.stop_tx())
        r.bind('<Control-l>', lambda e: self.log_qso())
        r.bind('<Control-n>', lambda e: self.new_qso())
        r.protocol('WM_DELETE_WINDOW', self.quit)
        self._refresh_station()
        self._refresh_suggestion(force=True)

    def _refresh_station(self):
        c = self.cfg
        cat = {'hamlib_launch': 'Hamlib', 'hamlib_existing': 'rigctld', 'none': 'off'}.get(c['cat_backend'], c['cat_backend'])
        if c['cat_backend'] != 'none' and c.get('cat_port'):
            cat += ' ' + c['cat_port']
        km = c['key_method']
        if km == 'serial':
            key = f"{c.get('key_line') or 'DTR'} {c.get('key_port') or '?'}"
        else:
            key = {'rigkeyer': "radio keyer", 'audio': 'audio tone'}.get(km, km)
        pm = c['ptt_method']
        if pm == 'VOX':
            ptt = 'break-in' if km in ('serial', 'rigkeyer') else 'VOX'
        elif pm in ('RTS', 'DTR'):
            ptt = f"{pm} {c.get('ptt_port') or c.get('cat_port') or '?'}"
        else:
            ptt = pm
        tx = ('MIC MODE - PC mic listens, you key' if c.get('mic_mode') else 'EXPERT - you key with your paddle') \
            if c.get('expert_mode') else f'key: {key} | PTT: {ptt}'
        self.lbl_station.config(text=f"{c['call'] or 'NO CALL'} ({c['license_class']}) | {c['grid']} | {c['rig_model_name']} | "
                                     f"CAT: {cat} | {tx}")

    def set_status(self, text, err=False):
        self.status.config(text=(' !! ' if err else ' ') + text, bg=TX if err else ACC)

    def sysmsg(self, s):
        self.txt.insert('end', f'\n[{s}]\n', 'sys')
        self.txt.see('end')

    # ================= audio / DSP =================
    def start_audio(self):
        self.eng.start_audio()
        if hasattr(self, 'btn_mute'):                    # keep the button honest after a restart
            on = bool(self.cfg.get('listen_on')) and self.eng.listen.on
            self.btn_mute.config(text='ON' if on else 'MUTED', bg=RX if on else TX)
            if self.cfg.get('listen_out') and not on and getattr(self, '_listen_wanted', False):
                self.set_status('Hear radio on PC: could not open those speakers - see Rig Setup > Audio', err=True)

    def stop_audio(self):
        self.eng.stop_audio()

    @staticmethod
    def _find_dev(label, kind):
        return find_dev(label, kind)

    # ================= rig / GridTracker loop =================
    # ================= TX =================
    def _apply_tx_backend(self):
        self.eng.apply_config()
        for t in self.tabs.values():
            if hasattr(t, 'on_config'):
                t.on_config()

    def tx_wpm(self):
        return self.eng.tx_wpm()

    def _toggle_emergency(self):
        """Emergency mode (FCC 97.403 / 97.405): lifts the callsign and license-guard blocks. Nothing else."""
        on = not self.cfg.get('emergency')
        self.cfg['emergency'] = on
        self.btn_emerg.config(text='EMERGENCY ON' if on else 'EMERGENCY')

    def _guard_toggled(self, save=True):
        on = self.v_guard.get()
        self.cfg['license_guard'] = on
        if on:
            self.lbl_guard.pack_forget()
        else:
            self.lbl_guard.config(text='GUARD OFF')
            self.lbl_guard.pack(side='left', padx=(4, 0))
        if save:
            save_cfg(self.cfg)
            self.set_status('License guard ' + ('ON - transmit is limited to your CW privileges.' if on else
                            'OFF - you are responsible for staying inside your privileges.'), err=not on)

    def check_tx(self):
        """License guard. -> True if we may transmit here (engine emits 'blocked' otherwise)."""
        return self.eng.check_tx()[0]

    def send(self, text):
        if not self.eng.send(text, owner=self.current_tab()):
            return False
        self.clear_banner('QSY')
        self.suggest_dirty = False
        return True

    def _f1(self):
        t = self.tabs.get(self.current_tab())
        if t and hasattr(t, 'f1'):
            t.f1()
        else:
            self.send_suggested()

    def send_suggested(self):
        if self.send(self.v_sug.get()) and self.alert and self.alert.severity != 'block':
            self.clear_banner()

    def send_macro(self, kind):
        self._pull_fields()
        self.send(Q.macro(kind, self.cfg, self.qso, self._rst_out()))

    def _send_free(self, keep_over=False):
        keep_over = keep_over or (self.cfg.get('emergency') and not self.cfg.get('call'))   # no DE <blank> endings
        full, code = self.ender.finish(self.v_free.get(), self.qso.call, keep_over)
        if full:
            self.send(full)
        self.v_free.set('')
        self._update_means()

    def _preview_free(self):
        t = self.v_free.get().strip()
        if not t or not self.v_plain.get():
            self._update_means()
            return
        full, code = self.ender.finish(t, self.qso.call)
        self.lbl_means.config(text=f'SENDS> {full}\nMEANS> {PL.translate(full, self.cfg["call"])} - '
                                   f'{Ender.explain(code, self.qso.call)}')

    def stop_tx(self):
        self.eng.stop_tx()
        self.sysmsg('TX aborted')

    def _ui(self, fn):
        """Run fn on the screen's thread (worker threads must never touch Tk directly)."""
        self.ui_q.put(('call', fn))

    # ---- band change / tuner / band conditions ----
    def _qsy_band(self, band):
        def job():
            try:
                hz, ok = self.eng.qsy_band(band)
                lic = self.cfg.get('license_class', 'Technician')
                msg = (f'{band}: {hz / 1e6:.3f} MHz - bottom of your {lic} CW privileges' if ok else
                       f'{band}: {hz / 1e6:.3f} MHz - listen only, no {lic} CW privileges on {band}')
                self._ui(lambda: self.set_status(msg, err=not ok))
            except Exception as e:
                m = f'Band change: {e}'
                self._ui(lambda: self.set_status(m, err=True))
        threading.Thread(target=job, daemon=True).start()

    def _tune(self):
        def job():
            ok, msg = self.eng.tune_antenna()
            self._ui(lambda: self._tune_done(ok, msg))
        threading.Thread(target=job, daemon=True).start()

    def _tune_done(self, ok, msg):
        if ok or msg != 'no CAT tuner':
            self.set_status(msg if ok else f'Tune: {msg}', err=not ok)
            return
        if self.cfg['key_method'] == 'rigkeyer':
            self.set_status("Tune: this radio has no CAT tuner command - press the radio's TUNE", err=True)
            return
        if messagebox.askyesno('Tune', 'This radio has no CAT tuner command.\n\nSend a 5-second carrier so an '
                               'automatic tuner (LDG etc.) can tune?\nTurn the power down first.',
                               parent=self.root):
            ok, msg = self.eng.tune_carrier(5)
            self.set_status(msg if ok else f'Tune: {msg}', err=not ok)

    COND_COL = {'good': '#3cdc3c', 'fair': '#ffe000', 'poor': '#ff3c00'}

    def _on_resize(self, e):
        if e.widget is not self.root:
            return
        if getattr(self, '_rs_job', None):
            self.root.after_cancel(self._rs_job)
        self._rs_job = self.root.after(200, self._apply_scale)

    def _apply_scale(self):
        self._rs_job = None
        w, h = self.root.winfo_width(), self.root.winfo_height()
        if w < 50 or h < 50:
            return
        bw, bh = self._base_wh
        s = max(0.85, min(w / bw, h / bh)) * self._text_mult
        s = round(s * 20) / 20                                   # 5 % steps: no reflow on tiny drags
        if not set_scale(s):
            return
        self._k = __import__('ui_theme').SCALE
        try:
            self.spec.config(height=int((58 if self.compact else 80) * self._k))
            self.sc_af.config(length=int(110 * self._k))
            self._spec_w = None                                  # rebuild the Hz grid at the new size
            self.morse.rescale()
            self.morse.render()
        except Exception:
            pass

    # ---------- transmit power (CAT) ----------
    def _power_from_radio(self, w):
        if w is None:
            self.sp_pwr.config(state='disabled')
            return
        self.sp_pwr.config(state='normal', to=self.eng.max_w())
        self.v_pwr.set(int(w))

    def _power_changed(self):
        try:
            w = int(self.v_pwr.get())
        except (tk.TclError, ValueError):
            return
        if getattr(self, '_pwr_job', None):
            self.root.after_cancel(self._pwr_job)

        def send():
            self._pwr_job = None

            def job():
                try:
                    got = self.eng.set_power_w(w)
                    self._ui(lambda: (self.v_pwr.set(got), self.set_status(f'Power set to {got} W')))
                except Exception as ex:
                    msg = f'Power: {ex}'
                    self._ui(lambda: self.set_status(msg, err=True))
            threading.Thread(target=job, daemon=True).start()
        self._pwr_job = self.root.after(300, send)

    # ---------- hear the radio on this PC (remote operators) ----------
    def _listen_moved(self):
        if getattr(self, '_listen_quiet', False) or not hasattr(self, 'btn_mute'):
            return
        v = self.sc_af.get() / 100
        self.eng.listen.volume = v
        self.cfg['listen_vol'] = round(v * 100)
        if not self.cfg.get('listen_on') and v > 0:      # turning it up = you want to hear it
            self.toggle_mute()

    def toggle_mute(self):
        on = not self.cfg.get('listen_on')
        ok, msg = self.eng.set_listen(on, self.sc_af.get() / 100)
        on = on and ok
        self.btn_mute.config(text='ON' if on else 'MUTED', bg=RX if on else TX)
        self.set_status(msg, err=not ok)
        if not ok:
            messagebox.showwarning('Hear radio on PC', msg)
        try:
            save_cfg(self.cfg)
        except Exception:
            pass
        return ok

    # ---------- clear spot to call CQ ----------
    def find_open_freq(self):
        band = Q.band_for(self.freq) if self.freq else ''
        if not band:
            self.set_status('Pick a BAND first (no frequency from the radio)', err=True)
            return None
        r = getattr(self.eng, 'rbn', None)
        busy = [sp['hz'] for sp in r.on_band(band)] if r is not None else []
        picks = Q.open_freqs(band, self.cfg.get('license_class', 'Technician'), busy)
        if not picks:
            self.set_status(f'No clear spot found on {band} inside your privileges - try another band', err=True)
            return None
        hz, gap = picks[0]
        self.tune_to(hz)

        def ensure():
            try:
                self.eng.ensure_mode()
            except Exception:
                pass
        threading.Thread(target=ensure, daemon=True).start()
        if self.current_tab() == 'qso':
            self.v_sug.set('QRL?')
            self.suggest_dirty = True
        other = ', '.join(f'{f / 1e6:.3f}' for f, _ in picks[1:])
        src = f'{len(busy)} stations heard on {band} by RBN' if r is not None else 'RBN off - not checked against live spots'
        self.set_status(f'Clear spot: {hz / 1e6:.4f} MHz ({src}). LISTEN first, send QRL? (F1) - if nobody '
                        f'answers, call CQ.' + (f'  Also clear: {other}' if other else ''))
        return hz

    # ---------- manual tuning (remote operators) ----------
    def _freq_wheel(self, e, step=100):
        self.tune_by(step if e.delta > 0 else -step)

    def tune_by(self, delta):
        """Step the radio's frequency. Rapid clicks/wheel add up; only the latest target goes to the radio."""
        base = getattr(self, '_tune_target', 0) or self.freq
        if not base:
            self.set_status("Can't tune: no frequency from the radio (CAT not connected)", err=True)
            return
        self._tune_target = int(base + delta)
        self._show_freq(self._tune_target)
        if getattr(self, '_tune_job', None):
            self.root.after_cancel(self._tune_job)
        self._tune_job = self.root.after(120, self._tune_send)

    def tune_to(self, hz):
        self._tune_target = int(hz)
        self._show_freq(self._tune_target)
        self._tune_send()

    def _tune_send(self):
        self._tune_job = None
        hz = getattr(self, '_tune_target', 0)
        if not hz:
            return

        def job():
            try:
                self.eng.tune_dial(hz)
                self._ui(lambda: self.set_status(f'Tuned to {hz / 1e6:.5f} MHz'))
            except Exception as ex:
                msg = f'Tune: {ex}'
                self._ui(lambda: self.set_status(msg, err=True))
            finally:
                def done():
                    if getattr(self, '_tune_target', 0) == hz:
                        self._tune_target = 0
                self._ui(done)
        threading.Thread(target=job, daemon=True).start()

    def _show_freq(self, f):
        self.lbl_freq.config(text=f'{f // 1000000}.{(f // 1000) % 1000:03d}.{(f % 1000) // 10:02d}')

    def _freq_entry(self):
        """Click the frequency: type a new one (7030, 7.030, 7030.5 or 7030500 all work)."""
        w = tk.Toplevel(self.root)
        w.title('Go to frequency')
        w.configure(bg=BG)
        w.transient(self.root)
        tk.Label(w, text='Frequency (kHz or MHz):', bg=BG, fg=FG, font=F(-20)).pack(padx=16, pady=(14, 6))
        v = caps(tk.StringVar(value=f'{self.freq / 1000:.2f}' if self.freq else ''))
        e = tk.Entry(w, textvariable=v, bg=PANEL, fg=FG, insertbackground=FG, font=F(-32), width=12,
                     relief='flat', justify='center')
        e.pack(padx=16)
        e.select_range(0, 'end')
        e.focus_set()

        def go(_=None):
            hz = parse_freq(v.get())
            if not hz:
                self.set_status(f'"{v.get()}" is not a frequency', err=True)
                return
            w.destroy()
            self.tune_to(hz)
        e.bind('<Return>', go)
        e.bind('<Escape>', lambda _: w.destroy())
        bar = tk.Frame(w, bg=BG)
        bar.pack(fill='x', padx=16, pady=12)
        ttk.Button(bar, text='Go', style='Send.TButton', command=go).pack(side='right')
        ttk.Button(bar, text='Cancel', command=w.destroy).pack(side='right', padx=8)
        w.var, w.go = v, go
        return w

    def _fit_freq(self, e):
        """Frequency fills the header bar (above the tuning buttons), as wide as the space allows."""
        size = int(min(e.height * 0.72, e.width / 4.4))
        size = max(24, size // 4 * 4)
        if size != getattr(self, '_freq_px', 0):
            self._freq_px = size
            self.lbl_freq.config(font=(UI, -size))

    def _build_cond(self, parent):
        f = tk.Frame(parent, bg=BG)
        f.grid(row=0, column=3, columnspan=2, rowspan=2, sticky='ne', padx=(8, 2))
        fs = -11 if self.compact else -13
        self._cond_head = tk.Label(f, text='BANDS', bg=BG, fg=DIM, font=F(fs))
        self._cond_head.grid(row=0, column=0, sticky='w')
        for c in (0, 3):                                   # a DAY / NIGHT heading over each dot column
            tk.Label(f, text='DAY', bg=BG, fg=ACC, font=F(fs)).grid(row=0, column=c + 1, padx=1)
            tk.Label(f, text='NITE', bg=BG, fg=DIM, font=F(fs)).grid(row=0, column=c + 2, padx=(1, 8))
        self._cond_dots = {}
        for i, p in enumerate(['80m-40m', '30m-20m', '17m-15m', '12m-10m']):
            r, c = 1 + i // 2, (i % 2) * 3
            tk.Label(f, text=p.replace('m', '') + ' ', bg=BG, fg=FG, font=F(fs)).grid(row=r, column=c, sticky='e')
            d = [tk.Label(f, text='\u25cf', bg=BG, fg=DIM, font=F(fs - 2)) for _ in range(2)]
            d[0].grid(row=r, column=c + 1)
            d[1].grid(row=r, column=c + 2, padx=(0, 8))
            self._cond_dots[p] = d
            self._cond_dot_tips = getattr(self, '_cond_dot_tips', {})
            self._cond_dot_tips[p] = (Tip(d[0], f'{p} by DAY: waiting for hamqsl.com'),
                                      Tip(d[1], f'{p} at NIGHT: waiting for hamqsl.com'))
        self._cond_tip = Tip(f, 'HF band conditions (N0NBH / hamqsl.com), refreshed every 30 min when online. '
                                'Green = good, yellow = fair, red = poor. DAY column = daytime, NITE = night.')
        if not self.cfg.get('bandcond_enable', True):
            self._cond_off('turned off - tick it in Rig Setup > Sounds & Chat')

    def _cond_off(self, why):
        self._cond_head.config(text='BANDS ?', fg=TX)
        for dl, nl in self._cond_dots.values():
            dl.config(fg=DIM)
            nl.config(fg=DIM)
        self._cond_tip.text = f'HF band conditions: {why}'
        for p, (td, tn) in getattr(self, '_cond_dot_tips', {}).items():
            td.text = tn.text = f'Band conditions: {why}'

    def _show_cond(self, c):
        if isinstance(c, dict) and c.get('error'):
            self._cond_off(f"couldn't reach hamqsl.com ({c['error']}) - trying again in a few minutes")
            return
        self._cond_head.config(text='BANDS', fg=DIM)
        for p, (dl, nl) in self._cond_dots.items():
            day, night = c['bands'].get(p, ('', ''))
            dl.config(fg=self.COND_COL.get(day.lower(), DIM))
            nl.config(fg=self.COND_COL.get(night.lower(), DIM))
            tips = getattr(self, '_cond_dot_tips', {}).get(p)
            if tips:
                tips[0].text = f'{p} by DAY: {day or "?"}'
                tips[1].text = f'{p} at NIGHT: {night or "?"}'
        words = '\n'.join(f"  {p}:  day {d or '?'}  /  night {n or '?'}" for p, (d, n) in c['bands'].items())
        self._cond_tip.text = (f"HF band conditions (N0NBH):\n{words}\n"
                               f"SFI {c['sfi']}  K {c['k']}  noise {c['noise']}  ({c['updated'].strip()})\n"
                               'Green = good, yellow = fair, red = poor.')

    # ---- updates ----
    # ---------- field / handheld (uConsole, laptops) ----------
    def _field_start(self):
        import field
        self._field = field
        self._field_tick()
        if self.cfg.get('gps_grid', True):
            self._gps = field.GPS(lambda la, lo, src: self.root.after(0, self._gps_fix, la, lo, src),
                                  self.cfg.get('gps_port', ''))
            self._gps.start()
        self._pad = field.Pad(lambda n: self.root.after(0, self._pad_button, n))
        if self._pad.start():
            self.set_status('Gamepad buttons on: A = send (F1)  B = STOP  X = log  Y = next tab')
        for k, fn in (('<Left>', lambda: self._dpad_tune(-100)), ('<Right>', lambda: self._dpad_tune(100)),
                      ('<Shift-Left>', lambda: self._dpad_tune(-1000)), ('<Shift-Right>', lambda: self._dpad_tune(1000)),
                      ('<Up>', lambda: self._dpad_station(-1)), ('<Down>', lambda: self._dpad_station(1))):
            self.root.bind(k, lambda e, f=fn, ud=k in ('<Up>', '<Down>'): f() if self._dpad_ok(e, ud) else None,
                           add='+')
        self.spec.bind('<Button-1>', lambda e: self.root.focus_set(), add='+')

    def _dpad_ok(self, e, updown=False):
        """D-pad / arrow keys drive the radio unless that key already means something where you are
        (left/right moves the cursor in a text box; up/down scrolls lists)."""
        w = e.widget
        busy = (tk.Text, tk.Spinbox, ttk.Combobox, ttk.Spinbox, ttk.Treeview, tk.Listbox, ttk.Notebook)
        if not updown:
            busy += (tk.Entry, ttk.Entry)
        return not isinstance(w, busy)

    def _dpad_tune(self, d):
        try:
            self.tune_by(d)
        except Exception:
            pass

    def _dpad_station(self, step):
        rows = [r for r in self.skim_rows if r[1]][:6]
        if not rows:
            self.set_status('Up/Down picks a station from ON FREQ - nobody decoded yet')
            return
        calls = [r[1] for r in rows]
        i = calls.index(self.qso.call) + step if self.qso.call in calls else (0 if step > 0 else len(rows) - 1)
        f, call = rows[i % len(rows)][0], rows[i % len(rows)][1]
        self.work_station(call, f)

    def _pad_button(self, n):
        act = {0: 'send', 1: 'stop', 2: 'log', 3: 'tab'}.get(n)
        if act == 'send':
            self._f1()
        elif act == 'stop':
            self.stop_tx()
        elif act == 'log':
            self.log_qso()
        elif act == 'tab':
            try:
                nb = self.nb
                nb.select((nb.index('current') + 1) % nb.index('end'))
            except Exception:
                pass
        else:
            self.set_status(f'Gamepad button {n}: not used')

    def _gps_fix(self, lat, lon, src):
        g = self._field.maidenhead(lat, lon)
        self._gps_grid = g
        cur = (self.cfg.get('grid') or '').upper()
        if not self.cfg.get('gps_grid', True) or cur[:6] == g or (len(cur) == 4 and cur == g[:4]
                                                                 and getattr(self, '_gps_told', False)):
            return
        self.cfg['grid'] = g
        try:
            save_cfg(self.cfg)
        except Exception:
            pass
        self._gps_told = True
        self._refresh_station()
        self.sysmsg(f'GPS: your grid square is now {g}')

    def _field_tick(self):
        self._apply_power()
        self.root.after(60000, self._field_tick)

    def _apply_power(self):
        if not hasattr(self, '_field'):
            return
        b = self._field.battery()
        lp = self.cfg.get('low_power', 'auto')
        want = lp == 'on' or (lp == 'auto' and b is not None and not b[1] and b[0] <= 30)
        if b is None:
            self.lbl_bat.config(text='LOW POWER' if want else '')
        else:
            pct, chg = b
            self.lbl_bat.config(text=f'BAT {pct}%{"+" if chg else ""}{"  LOW POWER" if want else ""}',
                                fg=TX if pct <= 20 and not chg else ACC if want else FG)
        if want != self.eng.low_power:
            self.eng.low_power = want
            self.start_audio()                              # rebuild decoders without / with the neural one
            self.set_status('Battery saver ON: neural decoder and skimmer paused, slower spectrum' if want
                            else 'Battery saver off: full decoding back on')

    def _offer_mic_mode(self):
        """Asked ONCE ever: set up, no radio link configured and no radio sound card plugged in.
        Anyone mid-way through setting up a radio (CAT chosen) is never asked."""
        c = self.cfg
        if c.get('mic_offered') or c.get('mic_mode') or c.get('expert_mode') or not c.get('setup_done') \
                or c.get('cat_backend', 'none') != 'none' or c.get('profile') == 'digirig_ht' or self._busy_modal():
            return
        try:
            from monitor import RADIO_CODEC_HINTS
            if any(h in d.lower() for d in dev_labels('input') for h in RADIO_CODEC_HINTS):
                return                                  # a radio sound card is plugged in
        except Exception:
            return
        c['mic_offered'] = True
        try:
            save_cfg(c)
        except Exception:
            pass
        if messagebox.askyesno(
                'No radio cable found',
                'No radio is connected to this computer.\n\nWant to use the computer\'s MICROPHONE instead? '
                'Set the radio next to the PC: the app types out what it hears and logs your contacts. '
                'You send with your own key or paddle.\n\n(Asked once only. Change it any time in the '
                'Setup Wizard.)', parent=self.root):
            apply_profile(c, 'mic')
            save_cfg(c)
            self._apply_tx_backend()
            self.start_audio()
            self._refresh_station()

    def _busy_modal(self):
        return any(isinstance(w, tk.Toplevel) and w.winfo_viewable() for w in self.root.winfo_children())

    def _whats_new_check(self):
        """First start after an update: show what changed since the last version this user ran."""
        seen = self.cfg.get('seen_version', '')
        if seen == __version__:
            return
        if not seen and not self.cfg.get('setup_done'):
            seen = __version__                  # brand-new install: nothing to show
        elif not seen:
            seen = '3.5.6'                      # updated from a version before this window existed
        self.cfg['seen_version'] = __version__
        try:
            save_cfg(self.cfg)
        except Exception:
            pass
        if seen != __version__:
            WhatsNewWindow(self.root, since=seen)

    def check_updates(self, quiet=False):
        """Look for a newer release on GitHub (background). quiet: only speak up when there is one."""
        def job():
            try:
                rel = UPD.latest()
            except Exception as e:
                m = f'Update check failed: {e}'
                if not quiet:
                    self._ui(lambda: self.set_status(m, err=True))
                return
            self._ui(lambda: self._update_found(rel, quiet))
        threading.Thread(target=job, daemon=True).start()

    def _update_found(self, rel, quiet):
        if rel and UPD.newer(rel['version']):
            self._update_rel = rel
            self.btn_update.config(text=f' NEW VERSION {rel["version"]} - click to update ')
            if not self.btn_update.winfo_ismapped():
                self.btn_update.pack(anchor='w', pady=(3, 0))
            if not getattr(self, '_upd_blinking', False):
                self._upd_blinking = True
                self._blink_update(True)
            self.set_status(f'ZBM2 CW Tool {rel["version"]} is out (you have {__version__}).')
            if not quiet:
                self._update_click()
        elif not quiet:
            self.set_status(f'You have the latest version ({__version__}).')

    def _blink_update(self, on):
        """Orange / black flash until clicked (or while downloading)."""
        b = self.btn_update
        if str(b.cget('state')) == 'disabled':
            b.config(bg=ACC, fg=BG)
            self._upd_blinking = False
            return
        b.config(bg=ACC if on else BG, fg=BG if on else ACC)
        self.root.after(600, lambda: self._blink_update(not on))

    def _update_click(self):
        rel = self._update_rel
        if not rel:
            return
        mode = UPD.how()
        if mode == 'installer':
            mb = f" ({rel['size'] / 1e6:.0f} MB)" if rel.get('size') else ''
            q = (f"Update to {rel['version']}?\n\nDownloads {rel['setup_name']}{mb} from github.com and installs it "
                 'over this one. Your settings and log are kept. The app closes and opens again.')
        elif mode == 'git':
            q = (f"Update to {rel['version']}?\n\nRuns git pull in {UPD.HERE}, then restarts the app. "
                 'Your settings and log are kept.')
        else:
            q = f"Version {rel['version']} is out (you have {__version__}).\n\nOpen the download page?"
        if not messagebox.askyesno('Update', q, parent=self.root):
            return
        self.btn_update.config(text=' Updating... ', state='disabled')

        def prog(p):
            self._ui(lambda: self.btn_update.config(text=f' Downloading {p * 100:.0f}% '))

        def job():
            try:
                what, arg = UPD.apply(rel, prog)
            except Exception as e:
                m = f'Update failed: {e}'
                self._ui(lambda: (self.set_status(m, err=True), self.btn_update.config(
                    text=f' NEW VERSION {rel["version"]} - click to update ', state='normal')))
                return
            if what == 'page':
                import webbrowser
                webbrowser.open(arg)
                self._ui(lambda: self.btn_update.config(
                    text=f' NEW VERSION {rel["version"]} - click to update ', state='normal'))
            else:
                self._ui(lambda: self.root.after(300, self.quit))
        threading.Thread(target=job, daemon=True).start()

    def set_cw_mode(self):
        try:
            m = self.eng.set_rig_mode()
            self.set_status(f'Rig set to {m}' if m else 'Rig refused the mode change', err=not m)
        except Exception as e:
            self.set_status(f'CAT: {e}', err=True)

    # ================= QSO =================
    def _rst_out(self):
        v = self.fields['rst_sent'].get().strip()
        return v or Q.rst_from_snr(self.decoder.snr if self.decoder else 30)

    def _pull_fields(self):
        q = self.qso
        q.call = self.fields['call'].get().strip().upper()
        q.rst_rcvd = self.fields['rst_rcvd'].get().strip().upper()
        q.name = self.fields['name'].get().strip().upper()
        q.qth = self.fields['qth'].get().strip().upper()
        q.grid = self.fields['grid'].get().strip().upper()

    def _push_fields(self):
        q = self.qso
        for k in ('call', 'rst_rcvd', 'name', 'qth', 'grid'):
            self.fields[k].set(getattr(q, k))
        if q.call and not self.fields['rst_sent'].get():
            self.fields['rst_sent'].set(self._rst_out())
        if q.call and q.call != getattr(self, '_looked', ''):
            self._looked = q.call
            self.lbl_lookup.config(text='')
            self.request_lookup(q.call)
        self._refresh_info()

    def _field_edited(self, key):
        old_call = self.qso.call
        self._pull_fields()
        if key == 'call' and self.qso.call != old_call:
            self.qso.time_on = self.qso.time_on or __import__('datetime').datetime.now(
                __import__('datetime').timezone.utc)
        self._refresh_info()
        self._refresh_suggestion(force=True)

    def _show_country(self, call):
        try:
            import dxcc
            e = dxcc.lookup(call) if call else None
        except Exception:
            e = None
        self.lbl_country.config(text=(f"{e['name']}  ({e['cont']}, CQ {e['cq']})" if e else
                                      ('country ?' if call else '')))

    def _refresh_info(self):
        q = self.qso
        if hasattr(self, 'lbl_country'):
            self._show_country(q.call)
        if q.call and not q.freq and self.freq:
            q.freq = self.freq                 # log the band the contact happened on
        self._show_heard()
        self._watch_unlogged()
        g = q.grid
        if g and self.cfg['grid'] and len(g) >= 4:
            try:
                km, brg = Q.dist_bearing(self.cfg['grid'], g)
                self.lbl_dist.config(text=f'{km * 0.621371:,.0f} mi / {km:,.0f} km\nbeam heading {brg:.0f} deg')
            except Exception:
                self.lbl_dist.config(text='')
        else:
            self.lbl_dist.config(text='')
        wk = Q.worked_before(self.cfg['log_path'], q.call)
        if wk:
            band = Q.band_for(self.freq)
            same = [x for x in wk if x[1] == band]
            self.lbl_wkd.config(text=f'WORKED BEFORE x{len(wk)}' + (f'  (DUPE on {band})' if same else '')
                                + f'\nlast {wk[-1][0]} {wk[-1][1]}'
                                + ('\nCONFIRMED on LoTW' if self.confirmed(q.call) else ''))
        else:
            self.lbl_wkd.config(text='new station' if q.call else '')
        names = {'idle': 'Listening', 'cq_heard': 'Heard a CQ', 'called_me': 'They called you',
                 'in_qso': 'In QSO', 'ending': 'Wrapping up'}
        s = names.get(q.state, q.state)
        if q.they_ended:
            s += ' | they sent 73'
        if q.want_agn:
            s += ' | they asked AGN'
        self.lbl_state.config(text=s)

    def _refresh_suggestion(self, force=False):
        if self.suggest_dirty and not force:
            return
        self.v_sug.set(self.qso.suggest(self.cfg, self._rst_out()))
        self.suggest_dirty = False

    def _gt_decode(self):
        q = self.qso
        if not q.call:
            return
        if q.state == 'cq_heard':
            msg = f'CQ {q.call} {q.grid[:4]}'.strip()
        else:
            msg = f'{self.cfg["call"]} {q.call} {q.grid[:4] or q.rst_rcvd}'.strip()
        if msg != self.last_gt_msg:
            self.last_gt_msg = msg
            snr = int(self.decoder.snr - 25) if self.decoder else 0
            self.gt.decode(msg, snr, self.v_tone.get())

    def _gt_heard(self, rows):
        """Every station we've copied in full goes to GridTracker (once a minute each), not just the partner."""
        import time as _t
        now = _t.time()
        sent = self.__dict__.setdefault('_gt_sent', {})
        for f0, call, wpm, snr, text, cid in rows:
            if call and call != self.qso.call and now - sent.get(call, 0) > 60:
                sent[call] = now
                to_me = self.cfg['call'].upper() in (text or '').upper()
                self.gt.decode(f'{self.cfg["call"]} {call}' if to_me else f'CQ {call}', int(snr - 25), int(f0))

    def log_qso(self, snap=None):
        """Log the contact (or a saved snapshot of one). Guards: no double logging, real band/frequency."""
        if snap is None:
            self._pull_fields()
            q = self.qso
            if not q.call:
                self.set_status('Nothing to log - no call')
                return False
            if q.logged and not messagebox.askyesno('Already logged', f'{q.call} is already in the log. Log it again?'):
                return False
            snap = self._snapshot()
        freq = snap['freq'] or self.freq or self.cfg.get('freq', 0)
        band = Q.band_for(freq)
        if not band and not messagebox.askyesno(
                'No frequency', f"Can't read the radio's frequency, so the band would be missing.\n\n"
                                f'Log {snap["call"]} anyway? (You can fix it in the LOG tab.)'):
            return False
        if self._recent_dupe(snap['call'], band) and not messagebox.askyesno(
                'Duplicate?', f'{snap["call"]} was logged on {band} in the last 15 minutes.\n\nLog it again?'):
            return False
        self.log_external(snap['call'], snap['grid'], snap['rst_sent'], snap['rst_rcvd'], snap['name'],
                          snap['qth'], time_on=snap['time_on'], freq=freq)
        self.sysmsg(f'LOGGED {snap["call"]} {band or "?"} {freq / 1e6:.4f} MHz  '
                    f'{snap["rst_sent"]}/{snap["rst_rcvd"]} {snap["name"]} {snap["qth"]} {snap["grid"]}'.rstrip())
        self.set_status(f'Logged {snap["call"]} on {band or "?"}')
        self._logged_keys.add((snap['call'], snap['time_on']))
        if snap['call'] == self.qso.call:
            self.qso.logged = True
            self.clear_banner('LOG')
            self.new_qso(ask=False)
        return True

    def _snapshot(self):
        q = self.qso
        return dict(call=q.call, grid=q.grid, rst_sent=self._rst_out(), rst_rcvd=q.rst_rcvd, name=q.name,
                    qth=q.qth, time_on=q.time_on, freq=q.freq or self.freq)

    def _recent_dupe(self, call, band):
        import datetime as _dt
        now = _dt.datetime.now(_dt.timezone.utc)
        try:
            recs = open(self.cfg['log_path'], encoding='utf-8', errors='replace').read().upper().split('<EOR>')[-60:]
        except OSError:
            return False
        for rec in recs:
            if f'<CALL:{len(call)}>{call.upper()} ' not in rec or (band and f'>{band} ' not in rec):
                continue
            m = re.search(r'<QSO_DATE_OFF:8>(\d{8}) .*?<TIME_OFF:6>(\d{6})', rec)
            if m:
                t = _dt.datetime.strptime(m.group(1) + m.group(2), '%Y%m%d%H%M%S').replace(tzinfo=_dt.timezone.utc)
                if (now - t).total_seconds() < 900:
                    return True
        return False

    def _watch_unlogged(self):
        """Called on every QSO update: nudge to log a finished contact; never lose one silently."""
        if not hasattr(self, 'fields'):
            return
        q = self.qso
        pend = self._pending
        if pend and pend['call'] != q.call and (pend['call'], pend['time_on']) not in self._logged_keys:
            self._pending = None
            self._offer_log(pend)                   # partner changed before LOG: ask, don't lose it
        if q.call and not q.logged and Q.qso_complete(q, self.fields['rst_sent'].get()):
            first = self._pending is None or self._pending['call'] != q.call
            self._pending = self._snapshot()
            if first:
                from alerts import Alert
                self.show_alert(Alert(code='LOG', severity='warn', reply='', label='CONTACT COMPLETE',
                                      plain=f'Your contact with {q.call} is complete.',
                                      action='press LOG (Ctrl+L) to save it in your log'), preload=False)

    def _offer_log(self, snap):
        if (snap['call'], snap['time_on']) in self._logged_keys:
            return
        band = Q.band_for(snap['freq'])
        if messagebox.askyesno('Log this contact?',
                               f'You finished a contact with {snap["call"]} but it is not in the log yet.\n\n'
                               f'{snap["call"]}  {band}  sent {snap["rst_sent"]}  rcvd {snap["rst_rcvd"]}  '
                               f'{snap["name"]}\n\nLog it now?'):
            self.log_qso(snap)

    def new_qso(self, ask=True):
        if ask:
            self._pull_fields()
            q = self.qso
            if q.call and not q.logged and Q.qso_complete(q, self.fields['rst_sent'].get()):
                self._offer_log(self._snapshot())
        self._pending = None
        self.clear_banner('LOG')
        self.eng.new_contact()
        self.user_edit.clear()
        self.qso.reset()
        self.fields['rst_sent'].set('')
        self._push_fields()
        self._refresh_suggestion(force=True)
        self.last_gt_msg = ''


    # ================= v3: tabs / alerts / earcons / logging / online =================
    TAB_NAMES = ['qso', 'chat', 'contest', 'practice', 'log']

    def _add_tab(self, title):
        f = tk.Frame(self.nb, bg=BG)
        self.nb.add(f, text=title)
        return f

    def current_tab(self):
        try:
            return self.TAB_NAMES[self.nb.index(self.nb.select())]
        except Exception:
            return 'qso'

    def set_sim(self, on):
        c = self.cfg
        self.v_sim.set(on)
        self.eng.set_sim(on, scenario=c['sim_scenario'], wpm=int(c['sim_wpm']), snr_db=float(c['sim_snr']),
                         qsb=bool(c['sim_qsb']), qrn=bool(c['sim_qrn']), callers=int(c['sim_callers']))
        self.sim_badge.config(bg=TX if on else BG, fg=BG if on else DIM,
                              text=' SIM ON - NOT ON THE AIR ' if on else ' SIM ')
        from config import __version__ as v
        self.root.title(f'ZBM2 CW Tool {v}' + ('   [SIMULATOR - practice only]' if on else ''))
        self.new_qso()
        if 'practice' in self.tabs:
            self.tabs['practice'].sim_changed(on)

    def ensure_tab(self, name):
        if name in self.tabs or name not in self.tab_frames:
            return self.tabs.get(name)
        if name == 'chat':
            from tab_chat import ChatTab as T
        elif name == 'contest':
            from tab_contest import ContestTab as T
        elif name == 'practice':
            from tab_practice import PracticeTab as T
        else:
            from tab_log import LogTab as T
        self.tabs[name] = T(self, self.tab_frames[name])
        if name == 'practice':
            self.eng.element_sink = self.tabs[name].element
        return self.tabs[name]

    def _tab_changed(self):
        self.current_tab_cached = self.current_tab()
        # noise gate holds back all-short-letter text; contest exchanges (5NN TU) are exactly that
        self.eng.textgate_on = self.current_tab_cached != 'contest'
        if self.eng.decoder:
            self.eng.decoder.textgate_on = self.eng.textgate_on
        if getattr(self.eng, 'soft', None) is not None:
            self.eng.soft.gate_on = self.eng.textgate_on
        self.ensure_tab(self.current_tab_cached)
        t = self.tabs.get(self.current_tab_cached)
        if t and hasattr(t, 'on_show'):
            t.on_show()

    # ---- DOS alert banner ----
    COND_CODES = ('QRM', 'QRN', 'QSB')

    def _show_rxcond(self):
        on = [c for c in self.COND_CODES if c in self.rx_conds]
        self.lbl_rxcond.config(text=' '.join(on), bg=ACC if on else PANEL, fg=BG if on else ACC)

    def show_alert(self, al, play=True, preload=True):
        if al.code == 'QSY':                    # TX block note: goes away by itself (QSY, next send, 20 s)
            self._qsy_at = self.freq
            if getattr(self, '_qsy_job', None):
                self.root.after_cancel(self._qsy_job)
            self._qsy_job = self.root.after(20000, lambda: self.clear_banner('QSY'))
        if al.code in self.COND_CODES:          # band trouble: small indicator, no banner, no inline tag
            self.rx_conds[al.code] = al
            self._show_rxcond()
            if preload and al.reply and self.qso.call and self.current_tab() == 'qso' and not self.suggest_dirty:
                self.v_sug.set(al.reply)
            self.alert_codes.add(al.code)
            return
        self.alert = al
        bad = al.severity == 'block'
        col = TX if bad else ACC
        label = al.label or 'NOTE'
        self.banner.config(bg=col, highlightbackground=col)
        self.b_head.config(text=f'*** {al.code} ***   {label}', bg=col)
        self.b_def.config(text=al.definition or '')
        act = f'   F1 = {al.action}' if al.reply and preload else (f'   {al.action}' if al.action else '')
        self.b_plain.config(text=f'{al.plain}{act}', fg=col)
        if not self.banner.winfo_ismapped():
            self.banner.pack(fill='x', pady=(0, 6), before=self.nb)
        self._blink(6, col)
        if play and al.severity != 'info':
            self.earcons.play('alert', {'PILEUP': 'QRZ?', 'QRO': 'QRO?'}.get(al.code, al.code))
        if preload and al.reply:
            if self.current_tab() == 'qso' and not self.suggest_dirty:
                self.v_sug.set(al.reply)
            t = self.tabs.get(self.current_tab())
            if t and hasattr(t, 'preload'):
                t.preload(al.reply)
        self.alert_codes.add(al.code)

    def _blink(self, n, col):
        if n <= 0 or not self.banner.winfo_ismapped():
            self.b_head.config(bg=col, fg=BG)
            return
        on = n % 2 == 0
        self.b_head.config(bg=col if on else BG, fg=BG if on else col)
        self.root.after(250, lambda: self._blink(n - 1, col))

    def clear_banner(self, code=None):
        if code in self.COND_CODES:
            self.rx_conds.pop(code, None)
            self._show_rxcond()
            self.alert_codes.discard(code)
            return
        if code and self.alert and self.alert.code != code:
            return
        self.alert = None
        self.banner.pack_forget()
        if code:
            self.alert_codes.discard(code)

    def _define_click(self, e):
        idx = self.txt.index(f'@{e.x},{e.y}')
        word = self.txt.get(f'{idx} wordstart', f'{idx} wordend').strip()
        line = self.txt.get(f'{idx} linestart', f'{idx} lineend')
        col = int(idx.split('.')[1])
        # include a trailing '?' or surrounding <> for prosigns
        m = re.search(r'<?[A-Z0-9]+>?\??', line[max(0, col - 6):col + 8])
        cand = [word, m.group(0) if m else '']
        for w in cand:
            d = qdefine(w) if w else None
            if d:
                from alerts import Alert
                self.show_alert(Alert(code=w.strip('<>').upper(), plain=PL.translate(w, self.cfg['call']),
                                      action='(click the banner to close)', reply='', severity='info',
                                      label=d[0], definition=d[1]), play=False, preload=False)
                return

    def _flash(self, txt):
        self.flash.config(text=txt.strip('<>'))
        self.flash.place(in_=self.spec, relx=1.0, x=-4, y=2, anchor='ne')
        self.flash.lift()
        if getattr(self, '_flash_job', None):
            self.root.after_cancel(self._flash_job)
        self._flash_job = self.root.after(2500, self.flash.place_forget)

    # ---- end of their over (central) ----
    def log_external(self, *args, **kw):
        return self.eng.log_external(*args, **kw)

    def save_audio(self, label=''):
        return self.eng.save_audio(label)

    def request_lookup(self, call):
        self.eng.request_lookup(call)

    def _apply_lookup(self, call, d):
        if not d:
            return
        if call == self.qso.call:
            for k in ('name', 'qth', 'grid'):
                if d.get(k) and not self.fields[k].get():
                    self.fields[k].set(d[k][:20] if k != 'grid' else d[k])
                    setattr(self.qso, k, self.fields[k].get())
            self.lbl_lookup.config(text=f"{d.get('source', '')}: {d.get('full_name', '')}\n{d.get('qth', '')} "
                                        f"{d.get('country', '')}" + ('\nLoTW user' if d.get('lotw') == '1' else ''))
            self._refresh_info()
            self._refresh_suggestion()
        if 'chat' in self.tabs:
            self.tabs['chat'].on_lookup(call, d)

    def save_lotw_conf(self, conf):
        self.eng.save_lotw_conf(conf)

    def confirmed(self, call):
        return self.eng.confirmed(call)

    # ================= UI pump =================
    def _poll(self):
        """Drain engine events. Text is batched so a fast sender costs one redraw per tick, not per character."""
        rx, txc = [], []
        latest = {}                                   # keep only the newest meter/spec/rig/skim per tick
        try:
            for _ in range(2000):
                kind, val = self.ui_q.get_nowait()
                if kind == 'rx':
                    rx.append(val)
                elif kind == 'txchar':
                    txc.append(val)
                    self.morse.tx(val, self.eng.tx.wpm)
                elif kind in ('meter', 'spec', 'rig', 'skim'):
                    latest[kind] = val
                else:
                    if txc and kind in ('txdone', 'txstart'):
                        self._tx_chars(''.join(txc))
                        txc = []
                    if rx and kind in ('segment', 'chat_seg'):
                        self._rx_text(''.join(rx))
                        rx = []
                    try:
                        self._event(kind, val)
                    except Exception:                  # one bad event must never stop the screen updating
                        import sys as _sys
                        _sys.excepthook(*_sys.exc_info())
        except queue.Empty:
            pass
        if rx:
            self._rx_text(''.join(rx))
        if txc:
            self._tx_chars(''.join(txc))
        for kind, val in latest.items():
            try:
                self._event(kind, val)
            except Exception:
                import sys as _sys
                _sys.excepthook(*_sys.exc_info())
        self._ctl_snapshot()
        self.root.after(30, self._poll)

    # ---------- Stream Deck / button boxes (control.py) ----------
    def _control_start(self):
        if not self.cfg.get('control_on', True):
            return
        import control
        self._ctl = control.ControlServer(lambda: dict(getattr(self, '_ctl_state', {})),
                                          lambda req: self.ui_q.put(('ctl', req)),
                                          self.cfg.get('control_port', control.PORT))
        if not self._ctl.start():
            self.set_status('Stream Deck: ' + self._ctl.err)

    def _ctl_snapshot(self):
        """Copy what a button needs to show into a plain dict (read by the server thread, never Tk)."""
        now = time.time()
        if now - getattr(self, '_ctl_t', 0) < 0.2:
            return
        self._ctl_t = now
        try:
            e, q = self.eng, self.qso
            f = int(e.freq or 0)
            self._ctl_state = {
                'version': __version__, 'freq': f, 'freq_text': self.lbl_freq.cget('text'),
                'band': Q.band_for(f) or '', 'mode': e.mode or '', 'rig_ok': bool(e.rig_ok),
                'on_air': bool(getattr(self, '_on_air', False)), 'call': q.call or '',
                'name': getattr(q, 'name', '') or '', 'state': getattr(q, 'state', ''),
                'rx_wpm': self.lbl_rxwpm.cget('text'), 'tx_wpm': self.tx_wpm(),
                'match': bool(self.v_match.get()), 'next': self.v_sug.get()[:60],
                'listen': bool(self.cfg.get('listen_on')) and bool(self.eng.listen.on),
                'volume': int(float(self.sc_af.get())),
                'copy': self.lbl_conf.cget('text').replace('COPY:', '').strip(),
                'expert': bool(self.cfg.get('expert_mode')),
                'line': ' '.join(self.txt.get('end-1c linestart -1 lines', 'end-1c').split())[-48:],
                'tx_line': ' '.join(getattr(self, '_ctl_txline', '').split())[-48:],
                'theme': {k: getattr(ui_theme, k) for k in ('BG', 'FG', 'DIM', 'ACC', 'TX', 'PANEL')},
            }
        except Exception:
            pass

    def _ctl_do(self, req):
        what = req.get('do')
        if what == 'send':
            self._f1()
        elif what == 'stop':
            self.stop_tx()
        elif what == 'log':
            self.log_qso()
        elif what == 'new':
            self.new_qso()
        elif what == 'macro':
            self.send_macro(str(req.get('kind')))
        elif what == 'tune':
            try:
                self.tune_by(max(-100000, min(100000, int(req.get('hz', 0)))))
            except (TypeError, ValueError):
                pass
        elif what == 'band':
            bands = list(BAND_CW)
            b = str(req.get('band', '')).upper()
            if b in ('+1', '-1', 'UP', 'DOWN'):
                cur = Q.band_for(self.eng.freq or 0)
                i = bands.index(cur) if cur in bands else 0
                b = bands[(i + (1 if b in ('+1', 'UP') else -1)) % len(bands)]
            if b in bands:
                self.v_band.set(b)
                self._qsy_band(b)
        elif what == 'listen':
            self.toggle_mute()
        elif what == 'open_freq':
            self.find_open_freq()
        elif what == 'match':
            self.v_match.set(not self.v_match.get())
            self._match_toggled()
        elif what == 'wpm':
            try:
                self.v_manual.set(max(5, min(50, int(self.v_manual.get()) + int(req.get('step', 0)))))
                self._manual_wpm_set()
            except (TypeError, ValueError, tk.TclError):
                pass
        elif what == 'volume':
            try:
                self.sc_af.set(max(0, min(100, float(self.sc_af.get()) + 5 * int(req.get('step', 0)))))
                self._listen_moved()
            except (TypeError, ValueError, tk.TclError):
                pass
        elif what == 'focus':
            self.root.deiconify()
            self.root.lift()
            self.root.focus_force()
        self._ctl_t = 0                                 # show the result on the keys right away

    def _rx_text(self, val):
        if self.cfg.get('expert_mode'):              # we also hear YOUR keying: split it out by "DE MYCALL"
            sp = getattr(self, '_selfsplit', None)
            my = (self.cfg.get('call') or '').upper()
            if sp is None or sp.my != my:
                sp = self._selfsplit = Q.SelfSplit(my)
            for txt, mine in sp.feed(val):
                if mine:
                    self.txt.insert('end', txt, 'tx')
                    self.txt.see('end')
                else:
                    self._rx_their(txt)
            while sp.done:
                over = sp.done.pop(0)
                self.qso.note_sent(over)
                self.eng.gt_tx_text = over
                self._push_fields()
                self._refresh_suggestion(force=True)
            return
        self._rx_their(val)

    def _rx_their(self, val):
        self.last_rx = (getattr(self, 'last_rx', '') + val)[-200:]
        self._eng_rx(val)
        self.txt.insert('end', val)
        if int(self.txt.index('end-1c').split('.')[0]) > 2000:
            self.txt.delete('1.0', '500.0')
        self.txt.see('end')
        self._pull_fields_soft()
        changed = self.qso.feed(val)
        if changed:
            self._push_fields()
            self._refresh_suggestion()
            self._gt_decode()
        elif self.qso.want_agn:
            self._refresh_suggestion()
        snr = self.decoder.snr if self.decoder else 0
        for t in self.tabs.values():
            t.on_rx(val, snr)

    def _tx_chars(self, val):
        self._ctl_txline = (getattr(self, '_ctl_txline', '') + val)[-120:]
        if not getattr(self, '_on_air', False):          # no speaker needed to know you're transmitting
            self._on_air = True
            self.status.config(text=' ON AIR - TRANSMITTING   (Esc = STOP)', bg=TX, fg=BG)
        self.txt.insert('end', val, 'tx')
        self.txt.see('end')
        t = self.tabs.get(self.tx_owner)
        if t and hasattr(t, 'on_txchar'):
            for c in val:
                t.on_txchar(c)

    def _event(self, kind, val):
        if kind == 'ctl':
            return self._ctl_do(val)
        if kind == 'meter':
            snr, wpm, locked, tone, key = val          # snr: real S/N in dB (500 Hz), None = nothing copied
            w = 0 if snr is None else int(max(0, min(1, (snr + 10) / 40)) * 120)
            if not hasattr(self, '_snr_bar'):
                self._snr_bar = self.snr_canvas.create_rectangle(0, 0, 0, 18, width=0)
            self.snr_canvas.coords(self._snr_bar, 0, 0, w, 18)
            self.snr_canvas.itemconfigure(self._snr_bar, fill=RX if key else LOW)
            self.lbl_snr.config(text='S/N  --' if snr is None else f'S/N {snr:+.0f} dB')
            self.lbl_rxwpm.config(text=f'{wpm:.0f}' if locked else '--')
            self.lbl_txwpm.config(text=str(self.tx_wpm()))
            if self.v_auto.get() and abs(tone - self.v_tone.get()) >= 10:
                self._tone_from_engine = True
                self.v_tone.set(int(round(tone / 10) * 10))
                self._tone_from_engine = False
            if 'chat' in self.tabs:
                self.tabs['chat'].on_key(key)
        elif kind == 'spec':
            self._draw_spec(*val)
        elif kind == 'skim':
            self.skim_rows = self._stable_calls(val)
            self._draw_callers()
            self._gt_heard(self.skim_rows)
        elif kind == 'rig':
            if self.alert and self.alert.code == 'QSY' and self.freq != getattr(self, '_qsy_at', self.freq):
                self.clear_banner('QSY')
            if self.rig_ok and not getattr(self, '_tune_target', 0):
                f = self.freq
                self.lbl_freq.config(text=f'{f // 1000000}.{(f // 1000) % 1000:03d}.{(f % 1000) // 10:02d}')
                self.lbl_rig.config(text=f'{self.mode}  {Q.band_for(f)} | '
                                        f'{"RTL-SDR" if self.eng.sdr and type(self.rig).__name__ == "NoRig" else self.rig.name}  [OK]')
                b = Q.band_for(f)
                if b and getattr(self, '_last_band', None) not in (None, b) and 'chat' in self.tabs:
                    self.tabs['chat'].clear(f'Band changed to {b} - new room.')
                if b:
                    self._last_band = b
                foc = str(self.root.tk.call('focus'))             # focus_get() raises while a list is open
                if b in BAND_CW and not foc.startswith(str(self.cb_band)) and 'popdown' not in foc:
                    self.v_band.set(b)
            else:
                self.lbl_rig.config(text=f'CAT: {self.rig_err or "not connected"}')
        elif kind == 'alerts':
            new, cleared, conf = val
            cols = {'good': RX, 'shaky': ACC, 'lost': TX, 'idle': DIM}
            self.lbl_conf.config(text=f'COPY: {conf.upper() if conf != "idle" else "--"}', fg=cols[conf])
            calls = [r for r in self.skim_rows if r[1]]
            for al in new:
                if al.code == 'QRM' and len(calls) >= 2:      # it's a pileup, not interference
                    from alerts import Alert
                    al = Alert(code='PILEUP', label='NOTE', severity='warn', reply='',
                               definition=f'{len(calls)} stations are calling at once: '
                                          + ', '.join(r[1] for r in calls[:5]),
                               plain='Pick ONE: click a call in ON FREQ (or type it) and press F1. '
                                     'The others will wait their turn.', action='')
                self.show_alert(al)
            for code in cleared:
                self.clear_banner(code)
                if code == 'QRM':
                    self.clear_banner('PILEUP')
        elif kind == 'segment':
            if self.current_tab() == 'qso':
                al = missing_fields_alert(self.qso)
                if al and 'AGN' not in self.alert_codes:
                    self.show_alert(al)
        elif kind == 'blocked':
            self.sysmsg('NOT SENT - ' + val)
            self.set_status(val, err=True)
            if not val.startswith('Expert mode'):
                self.show_alert(license_block_alert(val))
        elif kind == 'turbo_hint':
            from alerts import Alert
            who = val or 'They'
            self.show_alert(Alert(code='QRQ', severity='warn', reply='QRQ?',
                                  plain=f'{who} {"is" if val else "are"} sending with machine-perfect timing - '
                                        f'probably a computer, like you.',
                                  action='ask "QRQ?" and tick TURBO to speed both of you up'))
        elif kind == 'flash':
            self._flash(val)
        elif kind == 'call':
            val()
        elif kind == 'elem':
            self.morse.rx(*val)
        elif kind == 'rxtext':
            self.morse.rx_text(*val)
        elif kind == 'power':
            self._power_from_radio(val)
        elif kind == 'bandcond':
            self._show_cond(val)
        elif kind == 'rbn':
            self._rbn_counts = val
            self.cb_band.config(values=[f'{b}  {val[b]}' if val.get(b) else b for b in BAND_CW])
        elif kind == 'lookup':
            self._apply_lookup(*val)
        elif kind == 'status':
            self.set_status(val[0], err=val[1])
        elif kind == 'logged':
            if 'log' in self.tabs:
                self.tabs['log'].refresh()
        elif kind in ('chat_seg', 'buddy'):
            if 'chat' in self.tabs:
                self.tabs['chat'].on_event(kind, val)
        elif kind == 'practice':
            if 'practice' in self.tabs:
                self.tabs['practice'].on_text(val)
        elif kind == 'online_msg':
            self.set_status(val)
        elif kind == 'online_err':
            self.set_status(val, err=True)
        elif kind == 'txstart':
            self.txt.insert('end', '\n')
            if self.v_plain.get():
                if self.rx_seg.strip():
                    self._eng_line(PL.translate(self.rx_seg, self.cfg['call']), 'them')
                    self.rx_seg = ''
                if val:
                    self._eng_line(PL.translate(val, self.cfg['call']), 'me')
        elif kind == 'txdone':
            self._ctl_txline = ''
            if getattr(self, '_on_air', False):
                self._on_air = False
                self.set_status('Sent - listening')
            self.morse.tx_done()
            self.txt.insert('end', '\n')
            t = self.tabs.get(self.tx_owner)
            if t and hasattr(t, 'on_txdone'):
                t.on_txdone()
            self._refresh_info()
            self._refresh_suggestion(force=True)

    def _draw_spec(self, fr, db, rms, pk):
        c = self.spec
        W, H = max(c.winfo_width(), 100), int(c['height'])
        span = int(self.v_span.get() or 600)
        center = int(round(self.v_tone.get() / 50.0)) * 50
        lo, hi = center - span / 2, center + span / 2
        if getattr(self, '_spec_key', None) != (W, lo, hi):    # rebuild grid on resize / retune / span
            self._spec_key = (W, lo, hi)
            c.delete('all')
            step = 50 if span <= 600 else 100
            f0 = int(np.ceil(lo / step) * step)
            for f in range(f0, int(hi) + 1, step):
                x = (f - lo) / (hi - lo) * W
                major = f % (step * 2) == 0
                c.create_line(x, H - (8 if major else 4), x, H, fill=DIM)
                if major and 22 < x < W - 22:          # no half-cut labels at the edges
                    c.create_text(x, 9 * self._k, text=str(f), fill=DIM, font=F(-16))
            self._sp_line = c.create_line(0, 0, 1, 1, fill=RX, width=1)
            self._sp_box = c.create_rectangle(0, 0, 1, 1, outline=ACC)
            self._sp_txt = c.create_text(0, 0, text='', fill=ACC, font=F(-16))
            if getattr(self, 'morse', None):
                self.morse.render()
        m = (fr >= lo) & (fr <= hi)
        f, d = fr[m], db[m]
        if len(f) < 2:
            return
        floor = float(np.median(d))
        rng = max(float(np.max(d)) - floor + 10, 30)
        xs = (f - lo) / (hi - lo) * W
        ys = H - 4 - np.clip((d - floor + 5) / rng, 0, 1) * (H - 20 * self._k)
        c.coords(self._sp_line, *np.column_stack([xs, ys]).ravel().tolist())
        t = self.decoder.tone if self.decoder else self.v_tone.get()
        x = (t - lo) / (hi - lo) * W
        bw = 100 / (hi - lo) * W                 # decoder passband ~100 Hz
        c.coords(self._sp_box, x - bw / 2, 18 * self._k, x + bw / 2, H)
        c.delete('skim')
        for f0, call, wpm, snr, text, cid in self.skim_rows:
            if call and lo < f0 < hi:
                xx = (f0 - lo) / (hi - lo) * W
                tag = f'sk{cid}'
                c.create_line(xx, 30 * self._k, xx, H - 4, fill=DIM, dash=(2, 3), tags=('skim', tag))
                c.create_text(xx, 30 * self._k, text=f'{call} {wpm:.0f}', fill=BG, font=F(-16), anchor='s',
                              tags=('skim', tag, tag + 't'))
                bb = c.bbox(tag + 't')
                if bb:
                    c.create_rectangle(bb, fill=ACC if call == self.qso.call else FG, width=0, tags=('skim', tag))
                    c.tag_raise(tag + 't')
                c.tag_bind(tag, '<Button-1>', lambda e, cl=call, fq=f0: (self.work_station(cl, fq), 'break')[1])
        c.coords(self._sp_txt, x, H - 10 * self._k)
        c.itemconfigure(self._sp_txt, text=f'{t:.0f}')
        # level bar
        wl = 60                                  # horizontal level bar
        frac = min(1, max(0, (rms + 70) / 70))
        col = LOW if rms < -45 else RX if pk < -3 else TX
        if not hasattr(self, '_lv_bar'):
            self._lv_bar = self.lvl.create_rectangle(0, 0, 0, 10, fill=col, width=0)
            for lv_db in (-40, -10):
                x = (lv_db + 70) / 70 * wl
                self.lvl.create_line(x, 0, x, 10, fill=DIM)
        self.lvl.coords(self._lv_bar, 0, 0, frac * wl, 10)
        self.lvl.itemconfigure(self._lv_bar, fill=col)
        self.last_level = (rms, pk)
        self.lbl_lvl.config(text='CLIP!' if pk > -1 else 'low' if rms < -55 else f'{rms:.0f}dB',
                            fg=TX if pk > -1 else DIM)

    def _stable_calls(self, rows):
        """Drop half-copied calls: a call must look like a full callsign and repeat in 3 updates."""
        seen = self.__dict__.setdefault('_call_seen', {})
        now = set()
        out = []
        for r in rows:
            call = r[1]
            ok = bool(call) and re.fullmatch(Q.CALL_RE, call) and re.search(r'[A-Z]', call[:2]) \
                and call not in Q.NOT_CALLS
            if ok:
                now.add(call)
                seen[call] = seen.get(call, 0) + 1
            out.append(r if ok and seen[call] >= 3 else (r[0], '') + tuple(r[2:]))
        for c in list(seen):
            if c not in now:
                seen[c] = max(0, seen[c] - 1)
                if not seen[c]:
                    del seen[c]
        return out

    def _show_heard(self):
        q = self.qso
        if not q.call:
            self.lbl_heard.config(text='listening...', fg=DIM)
            return
        tone = self.decoder.tone if self.decoder else self.v_tone.get()
        wpm = self.lbl_rxwpm.cget('text')
        self.lbl_heard.config(text=f'{q.call}  @ {tone:.0f} Hz' + (f'  {wpm} wpm' if wpm.strip('- ') else ''),
                              fg=ACC if q.state in ('called_me', 'in_qso') else RX)

    def _draw_callers(self):
        self._show_heard()
        rows = [r for r in self.skim_rows if r[1]][:6]
        keys = [(r[1], int(r[0])) for r in rows]
        if keys != self._caller_keys:
            self._caller_keys = keys
            for w in self.callers.winfo_children():
                w.destroy()
            if not rows:
                tk.Label(self.callers, text='(nobody decoded yet)', bg=BG, fg=DIM, font=F(-16)).pack(side='left')
            for f, call, wpm, snr, text, cid in rows:
                chip = tk.Label(self.callers, text=f' {call} {wpm:.0f}wpm ', bg=ACC if call == self.qso.call else PANEL,
                                fg=BG if call == self.qso.call else FG, font=F(-16), cursor='hand2', padx=2)
                chip.pack(side='left', padx=3)
                chip.bind('<Button-1>', lambda e, c=call, fq=f: self.work_station(c, fq))
                Tip(chip, f'{call} at {f:.0f} Hz, {snr:.0f} dB: "{text.strip()[-50:]}"')

    def work_station(self, call, f):
        """Pileup pick: lock the main decoder on this signal and make them the QSO partner."""
        self.v_auto.set(False)
        self.v_tone.set(int(round(f / 10) * 10))
        self.eng.set_tone(int(round(f)), False)
        if self.qso.call != call:
            self.qso._new_partner(call)
            self.qso.state = 'called_me' if self.cfg['call'].upper() in ' '.join(
                r[4] for r in self.skim_rows if r[1] == call) else 'cq_heard'
            self.user_edit.clear()
            self._push_fields()
            self._refresh_suggestion(force=True)
        self.eng.room.partner = call
        self._caller_keys = None
        self._draw_callers()
        self.set_status(f'Working {call} at {f:.0f} Hz')

    def _spec_click(self, e):
        W = max(self.spec.winfo_width(), 100)
        lo, hi = self._spec_key[1], self._spec_key[2]
        f = lo + e.x / W * (hi - lo)
        # click a signal = lock onto that station; the tone still follows its drift
        self._tone_from_engine = True
        self.v_tone.set(int(round(f / 10) * 10))
        self._tone_from_engine = False
        self.v_auto.set(True)
        self.eng.set_tone(f, True, lock=True)
        self.set_status(f'Locked onto the signal at {f:.0f} Hz - click elsewhere to switch, or untick A and tick it again to search')
        self._save_quick()

    def _spec_zero_beat(self, e):
        """Double-click a signal: retune the radio so that station sits exactly on your tone (zero-beat)."""
        W = max(self.spec.winfo_width(), 100)
        lo, hi = self._spec_key[1], self._spec_key[2]
        f = lo + e.x / W * (hi - lo)
        tone = int(self.v_tone.get())
        if not self.freq:
            self.set_status("Can't zero-beat: no frequency from the radio", err=True)
            return
        lower = str(getattr(self.eng, 'mode', '')).upper() in ('CWR', 'LSB', 'PKTLSB')
        delta = int(round((tone - f) if lower else (f - tone)))
        self.tune_by(delta)
        self.set_status(f'Zero-beat: moved the radio {delta:+d} Hz to put that signal on your {tone} Hz tone')

    # ---------- plain English ----------
    def _toggle_plain(self):
        on = self.v_plain_cb.get()
        self.v_plain.set(on)
        if on:
            self.engf.pack(side='bottom', fill='both', expand=True, pady=(3 if self.compact else 6, 0), before=self.txt)
        else:
            self.engf.pack_forget()
        self.lbl_means.config(text='' if not on else self.lbl_means.cget('text'))
        self._update_means()
        self.cfg['plain_english'] = on
        save_cfg(self.cfg)

    def start_spot(self, call, hz):
        """Picked a new station from SPOTS: start clean (offer to log a finished contact first)."""
        call = (call or '').upper()
        self.new_qso()                          # asks "Log it now?" if the last contact was finished
        self._clear_all()
        self.rx_conds.clear()
        self._show_rxcond()
        self.clear_banner()
        q = self.qso
        q._new_partner(call)
        q.state = 'cq_heard'
        q.freq = int(hz or 0)
        self.user_edit.clear()
        self._push_fields()
        self._refresh_info()
        self._refresh_suggestion(force=True)
        self.last_gt_msg = ''
        self._gt_decode()                       # show the station on GridTracker right away
        self.sysmsg(f'NEW: {call}  {hz / 1e6:.4f} MHz (from SPOTS)' if hz else f'NEW: {call}')
        t = self.tabs.get('contest')
        if t is not None and getattr(t, 'session', None) is not None:
            t.session.reset()
            t.session.call = call
            t.typed.clear() if hasattr(t, 'typed') else None
            t.refresh()

    def _clear_all(self):
        """CLEAR: copy pane, plain-English pane and the ON FREQ callsign chips."""
        self.txt.delete('1.0', 'end')
        self.ptxt.delete('1.0', 'end')
        self.rx_seg = ''
        self.skim_rows = []
        sk = getattr(self.eng, 'skimmer', None)
        if sk is not None:
            sk.channels = []
        self._caller_keys = None
        self._draw_callers()

    def _eng_line(self, text, who):
        if not text:
            return
        self.ptxt.delete('live.first', 'live.last') if self.ptxt.tag_ranges('live') else None
        tag = 'me' if who == 'me' else 'them'
        prefix = 'YOU SENT: ' if who == 'me' else 'THEY SAID: '
        self.ptxt.insert('end', prefix + text + '\n', tag)
        if int(self.ptxt.index('end-1c').split('.')[0]) > 400:
            self.ptxt.delete('1.0', '100.0')
        self.ptxt.see('end')

    def _eng_rx(self, chunk):
        if not self.v_plain.get():
            return
        self.rx_seg += chunk
        mine = self.cfg['call']
        if PL.SEGMENT_END.search(self.rx_seg):
            self._eng_line(PL.translate(self.rx_seg, mine), 'them')
            self.rx_seg = ''
        else:
            done = self.rx_seg[:self.rx_seg.rfind(' ') + 1]
            if self.ptxt.tag_ranges('live'):
                self.ptxt.delete('live.first', 'live.last')
            if done.strip():
                self.ptxt.insert('end', '... ' + PL.translate(done, mine), 'live')
                self.ptxt.see('end')

    def _update_means(self):
        if not self.v_plain.get():
            self.lbl_means.config(text='')
            return
        t = PL.translate(self.v_sug.get(), self.cfg['call'])
        self.lbl_means.config(text=('MEANS> ' + t) if t else '')

    def _pull_fields_soft(self):
        # keep manual edits the user made in the side panel
        for k in self.user_edit:
            if k == 'rst_sent':
                continue
            v = self.fields[k].get().strip().upper()
            if v and v != getattr(self.qso, k):
                setattr(self.qso, k, v)

    # ================= settings =================
    def _match_toggled(self):
        self._save_quick()
        on = self.v_match.get()
        self.set_status('Sending at THEIR speed' + (f' {self.v_off.get():+d}' if self.v_off.get() else '') if on
                        else f'Sending at your fixed speed: {self.v_manual.get()} WPM')

    def _manual_wpm_set(self, typed=False):
        """You picked a speed: send at it (turns Match their speed off)."""
        try:
            w = int(self.v_manual.get())
        except (tk.TclError, ValueError):
            return
        if not 5 <= w <= 50:
            return
        changed = w != self.cfg.get('manual_wpm') or self.v_match.get()
        if self.v_match.get() and (not typed or w != self.cfg.get('manual_wpm')):
            self.v_match.set(False)
        self._save_quick()
        if changed:
            self.set_status(f'Sending at {w} WPM (Match their speed is off - tick it to follow them again)')

    def _save_quick(self):
        try:
            self.cfg.update(turbo=self.v_turbo.get(), turbo_wpm=int(self.v_turbo_wpm.get()))
        except (tk.TclError, AttributeError):
            pass
        self.cfg.update(spec_span=int(self.v_span.get()), match_wpm=self.v_match.get(), wpm_offset=self.v_off.get(),
                        manual_wpm=self.v_manual.get(), sidetone=self.v_sidetone.get(),
                        tone=self.v_tone.get(), auto_tone=self.v_auto.get())
        save_cfg(self.cfg)

    def _rxgain_changed(self):
        try:
            g = max(0, min(40, int(self.v_rxgain.get())))
        except (tk.TclError, ValueError):
            return
        self.cfg['rx_gain_db'] = g
        self._save_quick()

    def _tone_changed(self):
        """Tone typed / spun by the operator: with A on, lock onto that pitch and follow it."""
        try:
            self.eng.set_tone(int(self.v_tone.get()), self.v_auto.get(), lock=self.v_auto.get())
        except (tk.TclError, ValueError):
            return
        self._save_quick()

    def _auto_toggled(self):
        """A on: search the whole band for the strongest keyed signal. A off: stay on this tone."""
        try:
            if self.v_auto.get():
                self.eng.set_tone(None, True)
            else:
                self.eng.set_tone(int(self.v_tone.get()), False)
        except (tk.TclError, ValueError):
            return
        self._save_quick()

    def _sync_engine_vars(self):
        """Speed / tone controls write straight into the config the engine reads."""
        def upd(*_):
            try:
                self.cfg.update(match_wpm=self.v_match.get(), wpm_offset=int(self.v_off.get()),
                                manual_wpm=int(self.v_manual.get()), turbo=self.v_turbo.get(),
                                turbo_wpm=int(self.v_turbo_wpm.get()), sidetone=self.v_sidetone.get())
            except (tk.TclError, ValueError):
                pass
        for v in (self.v_match, self.v_off, self.v_manual, self.v_turbo, self.v_turbo_wpm, self.v_sidetone):
            v.trace_add('write', upd)
        upd()
        self.v_tone.trace_add('write', lambda *_: None if getattr(self, '_tone_from_engine', False)
                              else self._tone_changed())

    def open_settings(self):
        self.single('settings', lambda: SettingsDialog(self))

    def single(self, key, make):
        """One window per kind: a second click brings the open one to the front."""
        wins = self.__dict__.setdefault('_wins', {})
        o = wins.get(key)
        try:
            if o is not None and o.w.winfo_exists():
                o.w.deiconify()
                o.w.lift()
                o.w.focus_force()
                return o
        except Exception:
            pass
        o = wins[key] = make()
        return o

    def quit(self):
        try:
            if 'practice' in self.tabs:
                self.tabs['practice'].stop_serial()
        except Exception:
            pass
        self.eng.shutdown()            # also stops a rigctld we launched
        self._save_quick()
        self.root.destroy()


CAT_CHOICES = [('hamlib_launch', 'Hamlib - this app starts rigctld (pick radio + COM)'),
               ('hamlib_existing', 'Hamlib - connect to my running rigctld'),
               ('omnirig', 'OmniRig'),
               ('none', 'None (no CAT)')]
KEY_CHOICES = [('rigkeyer', "Radio's internal keyer via CAT (Hamlib)"),
               ('serial', 'Serial port line (DTR or RTS)'),
               ('audio', 'Audio tones into rig (DATA-U / USB mode)')]
PTT_CHOICES = [('VOX', 'None - radio break-in (CW) / VOX'), ('CAT', 'CAT command'),
               ('RTS', 'RTS line'), ('DTR', 'DTR line')]
HS_CHOICES = [('Default', 'Default'), ('None', 'None'), ('Hardware', 'Hardware (RTS/CTS)'),
              ('XONXOFF', 'XON/XOFF')]


def parse_freq(text):
    """'7030' / '7.030' / '7030.5' / '7030500' / '14 025' -> Hz (1.8-450 MHz), else 0."""
    t = str(text).strip().upper().replace(',', '.').replace(' ', '').rstrip('HZKM')
    try:
        v = float(t)
    except ValueError:
        return 0
    for mult in (1e6, 1e3, 1):                 # MHz, kHz, Hz - first that lands in the ham range wins
        hz = v * mult
        if 1.8e6 <= hz <= 450e6:
            return int(round(hz))
    return 0


def call_matches(call, q):
    """SPOTS search: '' = all; 'W6' = starts with W6; '6' = call area 6 (first digit); '*X' / 'K*6*' = pattern."""
    q = (q or '').strip().upper()
    call = (call or '').upper()
    if not q:
        return True
    if '*' in q or '?' in q:
        import fnmatch
        return fnmatch.fnmatchcase(call, q)
    if q.isdigit():
        parts = call.split('/')
        area = next((p for p in parts[1:] if len(p) == 1 and p.isdigit()), None)    # W1AW/6 -> 6
        if area is None:
            m = re.search(r'\d', max(parts, key=len))
            area = m.group(0) if m else None
        return area == q
    if call.startswith(q):
        return True
    return len(q) >= 3 and q.isalpha() and q in _country(call).upper()


def _country(call):
    try:
        import dxcc
        return dxcc.country(call)
    except Exception:
        return ''


class SpotsWindow:
    """CW stations the Reverse Beacon Network heard on a band in the last 10 minutes.
    Double-click (or Enter) tunes the radio to one."""

    def __init__(self, app, band=None):
        self.app = app
        w = self.w = tk.Toplevel(app.root)
        w.title('CW spots - Reverse Beacon Network')
        w.configure(bg=BG)
        top = tk.Frame(w, bg=BG)
        top.pack(fill='x', padx=8, pady=6)
        cur = Q.band_for(app.eng.freq) if app.eng.freq else ''
        self.v_band = tk.StringVar(value=band or (cur if cur in BAND_CW else '40M'))
        tk.Label(top, text='Band', bg=BG, fg=FG, font=F(-16)).pack(side='left')
        cb = ttk.Combobox(top, textvariable=self.v_band, values=list(BAND_CW), width=5, state='readonly')
        cb.pack(side='left', padx=6)
        cb.bind('<<ComboboxSelected>>', lambda e: self.refresh())
        self.v_all = tk.BooleanVar(value=False)
        ttk.Checkbutton(top, text='Heard anywhere (not just near me)', variable=self.v_all,
                        command=self.refresh).pack(side='left', padx=8)
        sf = tk.Frame(w, bg=BG)
        sf.pack(fill='x', padx=8, pady=(0, 4))
        tk.Label(sf, text='Find', bg=BG, fg=FG, font=F(-16)).pack(side='left')
        self.v_find = caps(tk.StringVar())
        ef = tk.Entry(sf, textvariable=self.v_find, bg=PANEL, fg=FG, insertbackground=FG, font=F(-20), width=10,
                      relief='flat')
        ef.pack(side='left', padx=6)
        ef.bind('<KeyRelease>', lambda e: self.refresh(rearm=False))
        ttk.Button(sf, text='Clear', command=lambda: (self.v_find.set(''), self.refresh(rearm=False))).pack(side='left')
        tk.Label(sf, text=' e.g. W6   6   JAPAN   *X', bg=BG, fg=DIM, font=F(-14)).pack(side='left')
        Tip(ef, 'Narrow the list: a prefix (W6, VE, JA), a call-area number (6 = W6/K6/N6/KO6...), '
                'a country (JAPAN, CANADA, HAWAII) or a pattern with * (K*6*, *X).')
        self.sort_col, self.sort_rev = 'khz', False
        self.lbl = tk.Label(w, text='', bg=BG, fg=DIM, font=F(-14), anchor='w')
        self.lbl.pack(fill='x', padx=8)
        k = __import__('ui_theme').SCALE
        ttk.Style().configure('Treeview', rowheight=int(24 * k), font=F(-16))
        ttk.Style().configure('Treeview.Heading', font=F(-16))
        w.geometry(f'{int(680 * k)}x{int(480 * k)}' if not app.compact else '560x380')
        cols = ('khz', 'call', 'cty', 'mark', 'wpm', 'db', 'age', 'what')
        self.tv = ttk.Treeview(w, columns=cols, show='headings', height=14)
        names = ('kHz', 'Call', 'Country', 'Status', 'WPM', 'dB', 'Age', 'Type')
        self._titles = dict(zip(cols, names))
        for c, t, wd in zip(cols, names, (90, 110, 150, 120, 55, 50, 60, 70)):
            self.tv.heading(c, text=t, command=lambda cc=c: self.sort_by(cc))
            self.tv.column(c, width=int(wd * k), anchor='w')
        self.tv.tag_configure('dupe', foreground=DIM)
        self.tv.tag_configure('visited', foreground=ACC)
        self.tv.tag_configure('new', foreground=FG)
        self.tv.pack(fill='both', expand=True, padx=8, pady=4)
        self.tv.bind('<Double-1>', lambda e: self.tune())
        self.tv.bind('<Return>', lambda e: self.tune())
        bar = tk.Frame(w, bg=BG)
        bar.pack(fill='x', pady=6)
        ttk.Button(bar, text='Tune to it', command=self.tune).pack(side='left', padx=8)
        ttk.Button(bar, text='Close', command=w.destroy).pack(side='right', padx=8)
        self._rows = {}
        self.refresh()

    def sort_by(self, col):
        """Click a column header: sort by it; click again to reverse."""
        self.sort_rev = (not self.sort_rev) if col == self.sort_col else col in ('db', 'wpm')
        self.sort_col = col
        for c, t in self._titles.items():
            self.tv.heading(c, text=t + ((' v' if self.sort_rev else ' ^') if c == self.sort_col else ''))
        self.refresh(rearm=False)

    def _sort_key(self, row):
        s, mark = row
        c = self.sort_col
        if c == 'khz':
            return s['hz']
        if c == 'call':
            return s['call']
        if c == 'cty':
            return (_country(s['call']), s['hz'])
        if c == 'mark':
            return ({'LOGGED (dupe)': 2, 'been there': 1}.get(mark, 0), s['hz'])
        if c == 'wpm':
            return s['wpm']
        if c == 'db':
            return s['snr']
        if c == 'age':
            return -s['t']
        return (s.get('kind', ''), s['hz'])

    def refresh(self, rearm=True):
        if not self.w.winfo_exists():
            return
        import time as _t
        r = getattr(self.app.eng, 'rbn', None)
        sel = self.tv.selection()
        keep = self._rows.get(sel[0], {}).get('call') if sel else None
        self.tv.delete(*self.tv.get_children())
        self._rows = {}
        if r is None:
            self.lbl.config(text='Off - set your callsign and turn on "Live CW activity" in Rig Setup.')
        else:
            band = self.v_band.get()
            logged = Q.worked_set(self.app.cfg.get('log_path', ''))
            rows = []
            for sp in r.on_band(band):
                if not (sp['near'] or self.v_all.get()):
                    continue
                call = sp['call'].upper()
                mark = ('LOGGED (dupe)' if (call, band) in logged else
                        'been there' if (call, band) in self.app.visited else '')
                rows.append((sp, mark))
            total = len(rows)
            rows = [x for x in rows if call_matches(x[0]['call'], self.v_find.get())]
            rows.sort(key=self._sort_key, reverse=self.sort_rev)
            now = _t.time()
            nd = 0
            for sp, mark in rows[:200]:
                tag = {'LOGGED (dupe)': 'dupe', 'been there': 'visited'}.get(mark, 'new')
                nd += tag == 'dupe'
                iid = self.tv.insert('', 'end', tags=(tag,), values=(
                    f"{sp['hz'] / 1000:.1f}", sp['call'].upper(), _country(sp['call']), mark, sp['wpm'], sp['snr'],
                    f"{int((now - sp['t']) // 60)} min", sp['kind']))
                self._rows[iid] = sp
                if keep and sp['call'] == keep:
                    self.tv.selection_set(iid)
            state = 'connected' if r.connected else 'connecting...'
            shown = f'{len(rows)} of {total}' if self.v_find.get().strip() else f'{total}'
            self.lbl.config(text=f'{shown} stations on {band}, {nd} already in your log ({state}). '
                                 f'Click a heading to sort. Double-click to tune.')
        if rearm:
            self.w.after(15000, self.refresh)

    def tune(self):
        sel = self.tv.selection()
        if not sel or sel[0] not in self._rows:
            return
        s = self._rows[sel[0]]
        app = self.app
        app.start_spot(s['call'], s['hz'])
        app.visited.add((s['call'].upper(), self.v_band.get()))
        self.tv.set(sel[0], 'mark', self.tv.set(sel[0], 'mark') or 'been there')
        if 'dupe' not in self.tv.item(sel[0], 'tags'):
            self.tv.item(sel[0], tags=('visited',))

        def job():
            try:
                hz = app.eng.qsy_freq(s['hz'])
                app._ui(lambda: app.set_status(f"{s['call']}: {hz / 1e6:.4f} MHz - listen, then click it on the "
                                               'spectrum if the tone is off'))
            except Exception as e:
                m = f'Tune: {e}'
                app._ui(lambda: app.set_status(m, err=True))
        threading.Thread(target=job, daemon=True).start()


def _lbl(choices, val):
    return dict(choices).get(val, choices[0][1])


def _val(choices, lbl):
    return {v: k for k, v in choices}.get(lbl, choices[0][0])


class SettingsDialog:
    def __init__(self, app):
        self.app = app
        self.c = dict(app.cfg)
        w = self.w = tk.Toplevel(app.root)
        w.title('Rig Setup - ZBM2 CW Tool')
        w.configure(bg=BG)
        w.transient(app.root)
        w.grab_set()
        k = __import__('ui_theme').SCALE
        sw, sh = w.winfo_screenwidth(), w.winfo_screenheight()
        w.geometry(f'{min(int(1100 * k), sw - 40)}x{min(int(760 * k), sh - 80)}+20+20')
        w.minsize(700, 420)
        # Save / Cancel first, docked at the bottom: always on screen however long a tab gets
        bf = tk.Frame(w, bg=PANEL, highlightthickness=1, highlightbackground=DIM)
        bf.pack(side='bottom', fill='x')
        self.lbl_save = tk.Label(bf, text='Changes take effect when you press SAVE.', bg=PANEL, fg=DIM, font=F(-16))
        self.lbl_save.pack(side='left', padx=12)
        ttk.Button(bf, text='SAVE  (Ctrl+S)', style='Send.TButton', command=self.save).pack(side='right', padx=10,
                                                                                         pady=8, ipadx=10, ipady=4)
        ttk.Button(bf, text='CANCEL  (Esc)', command=self.cancel).pack(side='right', pady=8, ipadx=6, ipady=4)
        w.bind('<Control-s>', lambda e: self.save())
        w.bind('<Control-S>', lambda e: self.save())
        w.bind('<Escape>', lambda e: self.cancel())
        self.ins = [''] + dev_labels('input')
        self.outs = [''] + dev_labels('output')
        self.v = {}
        self.models = []

        nb = ttk.Notebook(w)
        nb.pack(fill='both', expand=True, padx=8, pady=8)
        self.t_station = self._tab(nb, 'Station')
        self.t_radio = self._tab(nb, 'Radio / CAT')
        self.t_key = self._tab(nb, 'CW Keying & PTT')
        self.t_audio = self._tab(nb, 'Audio')
        self.t_gt = self._tab(nb, 'GridTracker & Log')
        self.t_snd = self._tab(nb, 'Sounds & Chat')
        self.t_on = self._tab(nb, 'Online')

        # ---- station ----
        t = self.t_station
        self._entry(t, 'call', 'Callsign')
        self._entry(t, 'grid', 'Grid square')
        self._entry(t, 'name', 'Name (sent)')
        self._entry(t, 'qth', 'QTH (sent)')
        self._combo(t, 'license_class', 'License class', Q.LICENSE_CLASSES, self.c['license_class'])
        theme_picker(t, self.app).pack(anchor='w', pady=(14, 4))

        # ---- radio / CAT ----
        t = self.t_radio
        self._combo(t, 'cat_backend', 'Rig control', [x[1] for x in CAT_CHOICES],
                    _lbl(CAT_CHOICES, self.c['cat_backend']), width=52, cb=self._radio_vis)
        self._entry(t, 'max_power_w', 'Radio max power (W)', width=6)
        self.f_hl = tk.Frame(t, bg=BG)
        self.f_ex = tk.Frame(t, bg=BG)
        self.f_om = tk.Frame(t, bg=BG)
        # hamlib launch
        f = self.f_hl
        r = self._row(f, 'Hamlib folder')
        self.v['hamlib_dir'] = tk.StringVar(value=self.c['hamlib_dir'] or RC.find_hamlib_bin())
        tk.Entry(r, textvariable=self.v['hamlib_dir'], bg=PANEL, fg=FG, insertbackground=FG,
                 relief='flat', width=40).pack(side='left', ipady=2)
        ttk.Button(r, text='Browse', command=self._browse).pack(side='left', padx=4)
        ttk.Button(r, text='Reload radios', command=self._load_models).pack(side='left')
        r = self._row(f, 'Hamlib version')
        self.lbl_hlver = tk.Label(r, text='', bg=BG, fg=FG, font=F(-16))
        self.lbl_hlver.pack(side='left')
        self.btn_hlupd = ttk.Button(r, text='Update Hamlib', command=self._update_hamlib)
        self.btn_hlupd.pack(side='left', padx=8)
        Tip(self.btn_hlupd, 'Downloads the newest Hamlib from github.com/Hamlib (checksum-verified) into this '
                            "app's own folder. Newer radios like the Yaesu FTX-1 need Hamlib 4.7 or later. "
                            'Your old Hamlib is left in place.')
        self.w.after(200, self._show_hlver)
        r = self._row(f, 'Search radios')
        self.v_search = tk.StringVar()
        es = tk.Entry(r, textvariable=self.v_search, bg=PANEL, fg=FG, insertbackground=FG,
                      relief='flat', width=20)
        es.pack(side='left', ipady=2)
        es.bind('<KeyRelease>', lambda e: self._filter_models())
        tk.Label(r, text='(type e.g. FTX, 991, 7300)', bg=BG, fg=DIM).pack(side='left', padx=6)
        r = self._row(f, 'Radio')
        self.v_model = tk.StringVar()
        self.cb_model = ttk.Combobox(r, textvariable=self.v_model, width=50, state='readonly')
        self.cb_model.pack(side='left')
        self.cb_model.bind('<<ComboboxSelected>>', lambda e: self._preview())
        r = self._row(f, 'CAT COM port')
        self.v['cat_port'] = tk.StringVar(value=self.c['cat_port'])
        self.cb_cat = ttk.Combobox(r, textvariable=self.v['cat_port'], width=36)
        self.cb_cat.pack(side='left')
        self.cb_cat.bind('<<ComboboxSelected>>', lambda e: self._strip_port(self.v['cat_port']))
        ttk.Button(r, text='Refresh', command=self._refresh_ports).pack(side='left', padx=4)
        self._combo(f, 'cat_baud', 'Baud', ['4800', '9600', '19200', '38400', '57600', '115200'],
                    str(self.c['cat_baud']), cb=self._preview)
        self._combo(f, 'cat_databits', 'Data bits', ['Default', '7', '8'], self.c['cat_databits'], cb=self._preview)
        self._combo(f, 'cat_stopbits', 'Stop bits', ['Default', '1', '2'], self.c['cat_stopbits'], cb=self._preview)
        self._combo(f, 'cat_handshake', 'Handshake', [x[1] for x in HS_CHOICES],
                    _lbl(HS_CHOICES, self.c['cat_handshake']), cb=self._preview)
        self._combo(f, 'cat_dtr', 'DTR line on CAT port', ['Default', 'On', 'Off'], self.c['cat_dtr'], cb=self._preview)
        self._combo(f, 'cat_rts', 'RTS line on CAT port', ['Default', 'On', 'Off'], self.c['cat_rts'], cb=self._preview)
        self._entry(f, 'rigctld_port', 'rigctld TCP port', width=8)
        self._combo(f, 'hamlib_ptt', 'Hamlib PTT method', ['RIG', 'RTS', 'DTR', 'NONE'],
                    self.c['hamlib_ptt'], cb=self._preview)
        self.lbl_cmd = tk.Label(f, bg=BG, fg=DIM, font=F(-16), wraplength=660, justify='left')
        self.lbl_cmd.pack(anchor='w', padx=10, pady=4)
        # hamlib existing
        f = self.f_ex
        self._entry(f, 'rigctld_host', 'rigctld host')
        self.v['rigctld_port_ex'] = tk.StringVar(value=str(self.c['rigctld_port']))
        r = self._row(f, 'rigctld port')
        tk.Entry(r, textvariable=self.v['rigctld_port_ex'], bg=PANEL, fg=FG, insertbackground=FG,
                 relief='flat', width=8).pack(side='left', ipady=2)
        # omnirig
        f = self.f_om
        self._combo(f, 'omnirig_rig', 'OmniRig rig', ['1', '2'], str(self.c['omnirig_rig']))
        r = self._row(f, 'OmniRig program')
        ttk.Button(r, text='Get / update OmniRig', command=lambda: __import__('webbrowser').open(
            'https://www.dxatlas.com/omnirig/')).pack(side='left')
        tk.Label(r, text='  (Windows only; its installer needs admin rights, so it updates itself outside this app)',
                 bg=BG, fg=DIM, font=F(-14)).pack(side='left')
        tk.Label(f, text='Configure the radio model + COM port inside OmniRig itself.\n'
                         'OmniRig cannot send CW text - use Serial or Audio keying.',
                 bg=BG, fg=DIM, justify='left').pack(anchor='w', padx=10, pady=6)
        bb = tk.Frame(t, bg=BG)
        bb.pack(side='bottom', fill='x', pady=6)
        ttk.Button(bb, text='Test CAT', command=self.test_cat).pack(side='left', padx=10)
        self.lbl_test = tk.Label(bb, text='', bg=BG, fg=ACC)
        self.lbl_test.pack(side='left')

        # ---- keying / PTT ----
        t = self.t_key
        self._check(t, 'expert_mode', 'EXPERT: I send with my own paddle/keyer (app decodes + logs, never transmits)')
        self._check(t, 'auto_rig_mode', 'Put the radio in CW mode for me (on start, BAND and SPOTS; DATA-U for tone keying)')
        self._combo(t, 'key_method', 'CW keying', [x[1] for x in KEY_CHOICES],
                    _lbl(KEY_CHOICES, self.c['key_method']), width=44, cb=self._warn)
        r = self._row(t, 'Keying COM port')
        self.v['key_port'] = tk.StringVar(value=self.c['key_port'])
        self.cb_key = ttk.Combobox(r, textvariable=self.v['key_port'], width=36)
        self.cb_key.pack(side='left')
        self.cb_key.bind('<<ComboboxSelected>>', lambda e: (self._strip_port(self.v['key_port']), self._warn()))
        self._combo(t, 'key_line', 'Keying line', ['DTR', 'RTS'], self.c['key_line'], cb=self._warn)
        tk.Label(t, text='CTS/DSR are inputs on a COM port and cannot key a radio - use DTR or RTS.',
                 bg=BG, fg=DIM).pack(anchor='w', padx=10)
        self._combo(t, 'ptt_method', 'PTT', [x[1] for x in PTT_CHOICES],
                    _lbl(PTT_CHOICES, self.c['ptt_method']), width=30, cb=self._warn)
        r = self._row(t, 'PTT COM port')
        self.v['ptt_port'] = tk.StringVar(value=self.c['ptt_port'])
        self.cb_ptt = ttk.Combobox(r, textvariable=self.v['ptt_port'], width=36)
        self.cb_ptt.pack(side='left')
        self.cb_ptt.bind('<<ComboboxSelected>>', lambda e: (self._strip_port(self.v['ptt_port']), self._warn()))
        self._entry(t, 'min_wpm', 'Never send slower than (WPM)', width=6)
        self._entry(t, 'max_wpm', 'Never send faster than (WPM)', width=6)
        self.lbl_warn = tk.Label(t, text='', bg=BG, fg=ACC, wraplength=660, justify='left')
        self.lbl_warn.pack(anchor='w', padx=10, pady=8)

        # ---- audio ----
        t = self.t_audio
        self._combo(t, 'rx_source', 'Receive from', ['Sound card / microphone', 'RTL-SDR (no radio audio)'],
                    'RTL-SDR (no radio audio)' if self.c.get('rx_source') == 'sdr' else 'Sound card / microphone',
                    width=30)
        self._entry(t, 'sdr_gain', 'RTL-SDR gain (dB, blank = auto)', width=6)
        self._combo(t, 'audio_in', 'RX: sound card from radio', self.ins, self.c['audio_in'], width=50)
        self._combo(t, 'audio_in_ch', 'RX channel', ['Left/Mono', 'Right'], self.c['audio_in_ch'])
        self._combo(t, 'audio_out', 'TX: sound card to radio', self.outs, self.c['audio_out'], width=50)
        self._combo(t, 'audio_out_ch', 'TX channel', ['Both', 'Left', 'Right'], self.c['audio_out_ch'])
        r = self._row(t, 'TX drive level')
        self.v['tx_drive'] = tk.IntVar(value=int(self.c['tx_drive']))
        tk.Scale(r, from_=0, to=100, orient='horizontal', variable=self.v['tx_drive'], length=260,
                 bg=BG, fg=FG, troughcolor=PANEL, highlightthickness=0).pack(side='left')
        ttk.Button(r, text='Tune 10 s', command=self._tune).pack(side='left', padx=6)
        ttk.Button(r, text='Stop', command=lambda: self.app.tx.stop()).pack(side='left')
        tk.Label(t, text='Tune sends a steady tone. Raise drive until power is full, then back off until\n'
                         'the radio\'s ALC meter shows nothing (HF). On an HT just keep it clean and not distorted.',
                 bg=BG, fg=DIM, justify='left').pack(anchor='w', padx=10)
        self._entry(t, 'ptt_lead_ms', 'PTT lead time (ms)', width=6)
        self._entry(t, 'ptt_tail_ms', 'PTT tail time (ms)', width=6)
        self._combo(t, 'sidetone_out', 'Sidetone speakers (NOT the rig)', self.outs, self.c['sidetone_out'], width=50)
        self._combo(t, 'listen_out', 'Hear the radio on this PC through (NOT the rig)', [''] + list(self.outs),
                    self.c.get('listen_out', ''), width=50)
        r = tk.Frame(t, bg=BG)
        r.pack(fill='x', padx=10, pady=8)
        ttk.Button(r, text='Windows Sound settings', command=lambda: os.system('start mmsys.cpl')
                   if os.name == 'nt' else None).pack(side='left')
        tk.Label(r, text='  Set the radio\'s sound card RX level so the RX bar sits in the middle (no CLIP).',
                 bg=BG, fg=DIM).pack(side='left')

        # ---- gridtracker / log ----
        t = self.t_gt
        r = self._row(t, 'Send to GridTracker')
        self.v['gt_enable'] = tk.BooleanVar(value=self.c['gt_enable'])
        ttk.Checkbutton(r, variable=self.v['gt_enable']).pack(side='left')
        self._entry(t, 'gt_host', 'UDP host')
        self._entry(t, 'gt_port', 'UDP port', width=8)
        self._entry(t, 'log_path', 'ADIF log file', width=60)

        # ---- sounds & chat ----
        t = self.t_snd
        self._combo(t, 'low_power', 'Battery saver', ['auto', 'on', 'off'], self.c.get('low_power', 'auto'), width=6)
        self._check(t, 'gps_grid', 'GPS keeps my grid square up to date (Linux: gpsd or uConsole AIO board)')
        self._check(t, 'control_on', 'Stream Deck / button box control (this PC only, port 8737)')
        self._check(t, 'visual_cues', 'Show every sound as a word on screen too (YOUR TURN, SENT, LOGGED...)')
        self._check(t, 'earcons_on', 'Morse earcons (UI sounds are real CW)')
        self._check(t, 'earcons_startup_only', 'Only the ZBM2 startup sound')
        self._check(t, 'bandcond_enable', 'HF band conditions (hamqsl.com, every 30 min)')
        self._check(t, 'rbn_enable', 'Live CW activity from the Reverse Beacon Network (logs in with your call)')
        self._check(t, 'update_check', 'Tell me when a new version is out (checks GitHub at startup)')
        self._entry(t, 'earcon_pitch', 'Earcon pitch Hz (differs from RX)', width=6)
        self._entry(t, 'earcon_wpm', 'Earcon character speed WPM', width=6)
        self._entry(t, 'earcon_vol', 'Earcon volume 0-1', width=6)
        self._check(t, 'earcon_speak', 'Also say the letter out loud (Windows)')
        tk.Label(t, text='Your rag-chew profile (CHAT tab quick buttons):', bg=BG, fg=ACC,
                 font=F(-16)).pack(anchor='w', padx=10, pady=(10, 2))
        self._entry(t, 'chat_rig', 'My rig (e.g. FTX1)')
        self._entry(t, 'chat_ant', 'My antenna (e.g. EFHW)')
        self._entry(t, 'chat_pwr', 'My power (e.g. 100W)', width=8)
        self._entry(t, 'chat_age', 'Age (optional)', width=6)
        self._entry(t, 'chat_lic', 'Years licensed (optional)', width=6)
        self._entry(t, 'rec_seconds', 'Audio replay buffer (seconds)', width=6)
        self._check(t, 'rec_autosave', 'Auto-save audio per QSO')

        # ---- online ----
        t = self.t_on
        tk.Label(t, text='QRZ.com (full lookups need a QRZ XML subscription)', bg=BG, fg=ACC,
                 font=F(-16)).pack(anchor='w', padx=10, pady=(8, 0))
        self._entry(t, 'qrz_user', 'QRZ username')
        self._entry(t, 'qrz_pass', 'QRZ password', show='*')
        self._entry(t, 'qrz_logbook_key', 'QRZ Logbook API key', show='*')
        tk.Label(t, text='HamQTH.com (free lookups - fallback if no QRZ)', bg=BG, fg=ACC,
                 font=F(-16)).pack(anchor='w', padx=10, pady=(8, 0))
        self._entry(t, 'hamqth_user', 'HamQTH username')
        self._entry(t, 'hamqth_pass', 'HamQTH password', show='*')
        tk.Label(t, text='LoTW (Logbook of the World)', bg=BG, fg=ACC,
                 font=F(-16)).pack(anchor='w', padx=10, pady=(8, 0))
        self._entry(t, 'lotw_user', 'LoTW username')
        self._entry(t, 'lotw_pass', 'LoTW password', show='*')
        r = self._row(t, 'TQSL program')
        self.v['tqsl_path'] = tk.StringVar(value=self.c['tqsl_path'] or ON.find_tqsl())
        tk.Entry(r, textvariable=self.v['tqsl_path'], bg=PANEL, fg=FG, insertbackground=FG, relief='flat',
                 width=40).pack(side='left', ipady=2)
        self._entry(t, 'tqsl_location', 'TQSL station location name')
        tk.Label(t, text='World Radio League (worldradioleague.com: Integrations > Developer API > Generate API key)',
                 bg=BG, fg=ACC, font=F(-16)).pack(anchor='w', padx=10, pady=(8, 0))
        self._entry(t, 'wrl_api_key', 'WRL API key (wrl_live_...)', show='*')
        rw = self._row(t, '')
        ttk.Button(rw, text='Test WRL key', command=self._test_wrl).pack(side='left')
        self._check(t, 'auto_lookup', 'Look up callsigns automatically')
        self._check(t, 'auto_qrz_upload', 'Auto-upload to QRZ Logbook')
        self._check(t, 'auto_lotw_upload', 'Auto-upload to LoTW (TQSL)')
        self._check(t, 'auto_wrl_upload', 'Auto-upload to World Radio League')
        r = tk.Frame(t, bg=BG)
        r.pack(fill='x', padx=10, pady=6)
        ttk.Button(r, text='Test lookup (W1AW)', command=self._test_lookup).pack(side='left')
        self.lbl_on = tk.Label(r, text='', bg=BG, fg=ACC, font=F(-16))
        self.lbl_on.pack(side='left', padx=8)
        tk.Label(t, text='Passwords go in the Windows Credential Manager (or config.json on this PC if there '
                         'is no credential store).', bg=BG, fg=DIM,
                 font=F(-16)).pack(anchor='w', padx=10)

        w.protocol('WM_DELETE_WINDOW', self.cancel)

        self._refresh_ports()
        self._load_models()
        self._radio_vis()
        self._warn()

    # ---------- widget helpers ----------
    def _tab(self, nb, title):
        """A tab whose contents scroll (mouse wheel or scrollbar) when they don't fit."""
        outer = tk.Frame(nb, bg=BG)
        nb.add(outer, text=title)
        cv = tk.Canvas(outer, bg=BG, highlightthickness=0)
        sb = ttk.Scrollbar(outer, orient='vertical', command=cv.yview)
        f = tk.Frame(cv, bg=BG)
        win = cv.create_window(0, 0, window=f, anchor='nw')
        cv.configure(yscrollcommand=sb.set)
        cv.pack(side='left', fill='both', expand=True)

        def fit(_e=None):
            cv.configure(scrollregion=(0, 0, f.winfo_reqwidth(), f.winfo_reqheight()))
            cv.itemconfigure(win, width=cv.winfo_width())
            if f.winfo_reqheight() > cv.winfo_height() + 2:
                if not sb.winfo_ismapped():
                    sb.pack(side='right', fill='y', before=cv)
            elif sb.winfo_ismapped():
                sb.pack_forget()
                cv.yview_moveto(0)
        f.bind('<Configure>', fit)
        cv.bind('<Configure>', fit)

        def wheel(e):
            if sb.winfo_ismapped():
                cv.yview_scroll(-1 if (getattr(e, 'delta', 0) > 0 or e.num == 4) else 1, 'units')

        def on(_e):                     # wheel scrolls this tab only while the mouse is over it
            for ev in ('<MouseWheel>', '<Button-4>', '<Button-5>'):
                cv.bind_all(ev, wheel)

        def off(_e):
            for ev in ('<MouseWheel>', '<Button-4>', '<Button-5>'):
                cv.unbind_all(ev)
        outer.bind('<Enter>', on)
        outer.bind('<Leave>', off)
        outer.bind('<Destroy>', off)
        return f

    def _row(self, parent, label):
        r = tk.Frame(parent, bg=BG)
        r.pack(fill='x', padx=10, pady=3)
        tk.Label(r, text=label, bg=BG, fg=FG, width=32, anchor='w', font=F(-16)).pack(side='left')
        return r

    def _entry(self, parent, key, label, width=40, show=''):
        r = self._row(parent, label)
        self.v[key] = tk.StringVar(value=str(self.c[key]))
        tk.Entry(r, textvariable=self.v[key], bg=PANEL, fg=FG, insertbackground=FG,
                 relief='flat', width=width, show=show).pack(side='left', ipady=2)

    def _check(self, parent, key, label):
        r = self._row(parent, label)
        self.v[key] = tk.BooleanVar(value=bool(self.c[key]))
        ttk.Checkbutton(r, variable=self.v[key]).pack(side='left')

    def _test_wrl(self):
        key = self.v['wrl_api_key'].get().strip()
        if not key:
            messagebox.showinfo('World Radio League', 'Paste your WRL API key first.', parent=self.w)
            return

        def job():
            try:
                msg, err = 'World Radio League: ' + ON.wrl_test(key), False
            except Exception as e:
                msg, err = f'World Radio League: {e}', True
            self.app._ui(lambda: (messagebox.showerror if err else messagebox.showinfo)(
                'World Radio League', msg, parent=self.w))
        threading.Thread(target=job, daemon=True).start()

    def _test_lookup(self):
        c = self._collect()
        lk = ON.Lookup(c)
        if not lk.enabled():
            self.lbl_on.config(text='enter QRZ or HamQTH login first')
            return
        self.lbl_on.config(text='looking up...')

        def job():
            try:
                d = lk.lookup('W1AW')
                msg = f"[OK] {d.get('source')}: {d.get('full_name') or d.get('name')} {d.get('qth', '')}"
            except Exception as e:
                msg = f'[!!] {e}'
            self.app._ui(lambda: self.lbl_on.config(text=msg[:70]))
        threading.Thread(target=job, daemon=True).start()

    def _combo(self, parent, key, label, values, cur, width=20, cb=None):
        r = self._row(parent, label)
        self.v[key] = tk.StringVar(value=cur)
        c = ttk.Combobox(r, textvariable=self.v[key], values=values, width=width, state='readonly')
        c.pack(side='left')
        if cb:
            c.bind('<<ComboboxSelected>>', lambda e: cb())
        return c

    @staticmethod
    def _strip_port(var):
        var.set(var.get().split(' ')[0])

    def _show_hlver(self):
        import hamlibupd
        d = self.v['hamlib_dir'].get()
        v = hamlibupd.installed_version(d) if d else None
        self.lbl_hlver.config(text=v or 'not found', fg=FG if v else TX)

    def _update_hamlib(self):
        import threading
        import hamlibupd
        self.btn_hlupd.state(['disabled'])
        say = lambda m: self.app._ui(lambda: self.lbl_hlver.config(text=m[:70], fg=ACC))

        def work():
            try:
                ver, bindir = hamlibupd.update(say)
            except Exception as e:
                msg = str(e)
                self.app._ui(lambda: (self.btn_hlupd.state(['!disabled']), self._show_hlver(),
                                         messagebox.showerror('Update Hamlib', msg, parent=self.w)))
                return

            def done():
                self.btn_hlupd.state(['!disabled'])
                self.v['hamlib_dir'].set(bindir)
                self._load_models()
                self._show_hlver()
                messagebox.showinfo('Update Hamlib', f'Hamlib {ver} is installed and selected.\n'
                                    'Press Save; the radio link restarts with the new version.', parent=self.w)
            self.app._ui(done)
        threading.Thread(target=work, daemon=True, name='hamlib-update').start()

    def _browse(self):
        from tkinter import filedialog
        d = filedialog.askdirectory(parent=self.w, title='Folder containing rigctld.exe')
        if d:
            self.v['hamlib_dir'].set(d)
            self._load_models()

    def _refresh_ports(self):
        ports = [f'{p}  {d}' for p, d in RC.list_com_ports()]
        for cb in (self.cb_cat, self.cb_key, self.cb_ptt):
            cb['values'] = ports

    def _load_models(self):
        self.models = RC.list_hamlib_models(self.v['hamlib_dir'].get())
        self._filter_models()
        want = int(self.c['rig_model'])
        for m in self.models:
            if m[0] == want:
                self.v_model.set(self._mlabel(m))
                break
        self._preview()

    @staticmethod
    def _mlabel(m):
        return f'{m[1]} {m[2]}   (#{m[0]})'

    def _filter_models(self):
        q = self.v_search.get().strip().lower()
        rows = [m for m in self.models if q in f'{m[1]} {m[2]} {m[0]}'.lower()] if q else self.models
        self.cb_model['values'] = [self._mlabel(m) for m in rows]
        if q and rows and len(rows) <= 3:
            self.v_model.set(self._mlabel(rows[0]))
            self._preview()

    def _model_no(self):
        m = re.search(r'#(\d+)\)', self.v_model.get())
        return int(m.group(1)) if m else int(self.c['rig_model'])

    def _radio_vis(self):
        b = _val(CAT_CHOICES, self.v['cat_backend'].get())
        for f in (self.f_hl, self.f_ex, self.f_om):
            f.pack_forget()
        {'hamlib_launch': self.f_hl, 'hamlib_existing': self.f_ex, 'omnirig': self.f_om}.get(
            b, tk.Frame(self.t_radio)).pack(fill='x')
        self._preview()
        self._warn()

    def _preview(self):
        try:
            c = self._collect()
            if c['cat_backend'] == 'hamlib_launch':
                cmd = RC.make_rig(c).command_line()
                self.lbl_cmd.config(text='Runs: ' + ' '.join(f'"{x}"' if ' ' in x else x for x in cmd))
        except Exception:
            pass

    def _warn(self):
        try:
            c = self._collect()
        except Exception:
            return
        msgs = []
        catport = c['cat_port'] if c['cat_backend'] == 'hamlib_launch' else None
        if c['key_method'] == 'rigkeyer' and c['cat_backend'] in ('omnirig', 'none'):
            msgs.append('OmniRig / no-CAT cannot send CW text - choose Serial or Audio keying.')
        if c['key_method'] == 'serial':
            if catport and c['key_port'] == catport:
                msgs.append(f'{catport} is the CAT port. Key on the radio\'s second (Standard) COM port, '
                            'and set the radio\'s PC KEYING menu to the same line.')
            else:
                msgs.append(f'Set the radio\'s PC KEYING menu to {c["key_line"]}. Turn break-in ON.')
        if c['key_method'] == 'audio':
            msgs.append('Radio in DATA-U (or USB) with USB audio input selected. Keep ALC at zero.')
            if c['ptt_method'] == 'VOX':
                msgs.append('PTT is None - the radio\'s VOX must be on, or pick CAT / RTS / DTR.')
        if c['ptt_method'] == 'CAT' and c['cat_backend'] == 'none':
            msgs.append('CAT PTT needs a rig control backend.')
        if c['ptt_method'] in ('RTS', 'DTR') and catport and c['ptt_port'] == catport:
            msgs.append('PTT line on the CAT port: set rigctld\'s matching line to Default so it is not fought over.')
        self.lbl_warn.config(text='\n'.join('* ' + m for m in msgs))

    # ---------- collect / save ----------
    def _collect(self):
        c = dict(self.c)
        g = lambda k: self.v[k].get()
        c['cat_backend'] = _val(CAT_CHOICES, g('cat_backend'))
        c['key_method'] = _val(KEY_CHOICES, g('key_method'))
        c['ptt_method'] = _val(PTT_CHOICES, g('ptt_method'))
        c['cat_handshake'] = _val(HS_CHOICES, g('cat_handshake'))
        for k in ('call', 'grid', 'name', 'qth'):
            c[k] = g(k).strip().upper()
        c['license_class'] = g('license_class')
        c['audio_in_ch'], c['audio_out_ch'] = g('audio_in_ch'), g('audio_out_ch')
        c['hamlib_ptt'] = g('hamlib_ptt')
        c['tx_drive'] = int(g('tx_drive'))
        c['ptt_lead_ms'], c['ptt_tail_ms'] = int(g('ptt_lead_ms')), int(g('ptt_tail_ms'))
        c['max_power_w'] = max(1, int(g('max_power_w') or 100))
        for k in ('hamlib_dir', 'cat_port', 'cat_databits', 'cat_stopbits', 'cat_dtr', 'cat_rts',
                  'rigctld_host', 'key_port', 'key_line', 'ptt_port', 'audio_in', 'audio_out',
                  'sidetone_out', 'listen_out', 'gt_host', 'log_path'):
            c[k] = g(k).split('  ')[0].strip() if k.endswith('port') and k != 'rigctld_port' else g(k).strip()
        c['cat_baud'] = int(g('cat_baud'))
        c['rigctld_port'] = int(g('rigctld_port_ex') if c['cat_backend'] == 'hamlib_existing'
                                else g('rigctld_port'))
        c['omnirig_rig'] = int(g('omnirig_rig'))
        c['min_wpm'], c['max_wpm'] = int(g('min_wpm')), int(g('max_wpm'))
        c['gt_enable'] = bool(g('gt_enable'))
        c['gt_port'] = int(g('gt_port'))
        for k in ('expert_mode', 'control_on', 'visual_cues', 'auto_rig_mode', 'bandcond_enable', 'rbn_enable', 'update_check', 'earcons_on', 'earcons_startup_only', 'earcon_speak', 'rec_autosave', 'auto_lookup', 'auto_qrz_upload', 'auto_wrl_upload',
                  'auto_lotw_upload'):
            c[k] = bool(g(k))
        c['rx_source'] = 'sdr' if g('rx_source').startswith('RTL') else 'audio'
        c['sdr_gain'] = str(g('sdr_gain')).strip()
        c['low_power'] = g('low_power')
        c['gps_grid'] = bool(g('gps_grid'))
        c['earcon_pitch'], c['earcon_wpm'] = int(g('earcon_pitch')), int(g('earcon_wpm'))
        c['earcon_vol'] = float(g('earcon_vol'))
        c['rec_seconds'] = max(30, int(g('rec_seconds')))
        for k in ('chat_rig', 'chat_ant', 'chat_pwr', 'chat_age', 'chat_lic', 'tqsl_location'):
            c[k] = g(k).strip().upper() if k.startswith('chat') else g(k).strip()
        for k in ('qrz_user', 'qrz_pass', 'qrz_logbook_key', 'hamqth_user', 'hamqth_pass', 'lotw_user',
                  'lotw_pass', 'tqsl_path', 'wrl_api_key'):
            c[k] = g(k).strip()
        c['rig_model'] = self._model_no()
        lbl = self.v_model.get()
        c['rig_model_name'] = lbl.split('   (#')[0] if lbl else c['rig_model_name']
        return c

    def _tune(self):
        c = self._collect()
        c['emergency'] = self.app.cfg.get('emergency', False)   # this dialog doesn't own it
        c['theme'] = ui_theme.THEME
        self.app.cfg.update(c)
        self.app._apply_tx_backend()
        if self.app.tx.busy.is_set() or not self.app.eng.check_tx()[0]:
            return
        self.app.tx.tone = self.app.v_tone.get()
        self.app.tx.tune(10)

    def test_cat(self):
        try:
            c = self._collect()
        except ValueError as e:
            self.lbl_test.config(text=f'Bad value: {e}')
            return
        self.lbl_test.config(text='Testing...')
        self.w.update_idletasks()
        try:
            self.app.rig.close()          # free the COM port / stop our rigctld
        except Exception:
            pass
        rig = RC.make_rig(c)
        try:
            rig.connect()
            f = rig.get_freq()
            m, _ = rig.get_mode()
            self.lbl_test.config(text=f'[OK] {rig.name}: {f / 1e6:.6f} MHz  {m}', fg=RX)
        except Exception as e:
            self.lbl_test.config(text=f'[!!] {e}', fg=TX)
        finally:
            rig.close()

    def save(self):
        try:
            new = self._collect()
        except ValueError as e:
            messagebox.showerror('Rig Setup', f'Bad value: {e}', parent=self.w)
            return
        a = self.app
        new['theme'] = ui_theme.THEME                  # picked live; this dialog's copy may be older
        a.cfg.update(new)
        save_cfg(a.cfg)
        a._apply_tx_backend()
        a._apply_power()
        if a.cfg.get('control_on', True) and not getattr(a, '_ctl', None):
            a._control_start()
        elif not a.cfg.get('control_on', True) and getattr(a, '_ctl', None):
            a._ctl.stop()
            a._ctl = None
        a._refresh_station()
        a.start_audio()
        a.rec.set_rate(a.fs, new['rec_seconds'])
        a._refresh_suggestion(force=True)
        self.w.destroy()

    def cancel(self):
        self.app._apply_tx_backend()     # restore whatever Test CAT closed
        self.w.destroy()


QUICK_START = [
    ('FIRST TIME', [
        'Setup Wizard (top right) walks you through: your call, radio, COM ports, audio, keying.',
        'Radio in CW mode, 500 Hz filter, AGC FAST, DNF / NB / DNR off. Tune your antenna for the band.',
        'Turn the radio audio up until the RX level bar sits in the middle (not CLIP).',
    ]),
    ('COPYING A STATION', [
        'Find CW on the band (e.g. 7.030-7.060, 14.030-14.060). The A box auto-picks the strongest signal.',
        'Or click a signal on the spectrum to lock onto it. Text prints about 2 s behind the audio.',
        'PLAIN ENGLISH under the copy says what the shorthand means. The THEM panel fills in call, RST, name, QTH.',
        'CLEAR wipes the copy, plain English and ON FREQ list.',
    ]),
    ('MAKING A CONTACT', [
        'The NEXT box writes your reply for you. F1 sends it at their speed (Match their speed).',
        'F2 CQ   F3 answer   F4 report   F5 73   F6 AGN?   F7 QRS (slower)   F8 your call.',
        'No F-keys (uConsole, small keyboards)? Ctrl+1 ... Ctrl+8 do the same as F1 ... F8.',
        'BAND list next to the frequency changes band by CAT (back to where you were on it). TUNE starts the\n'
        "    radio's antenna tuner. BANDS dots: green good, yellow fair, red poor (day / night).",
        'The dits and dahs over the spectrum: orange = what you are hearing, red = what you are sending.',
        'Esc stops sending. LOG (Ctrl+L) saves the QSO; NEW (Ctrl+N) starts the next one.',
        'Nothing transmits until you press a key. The License guard checkbox (top right) keeps you inside your\n'
        '    class\'s CW segments; untick it only if you know your privileges (a red GUARD OFF shows).',
    ]),
    ('NO RADIO YET?', [
        'Click SIM: practice stations call CQ and answer you through the speakers. Nothing goes on the air.',
        'PRACTICE tab: key it yourself and get your fist graded.',
    ]),
    ('IF SOMETHING IS WRONG', [
        'Nothing decodes: check the RX level bar, the tone box, and that the radio is in CW mode.',
        'Not transmitting: Rig Setup > keying. Yaesu FTX-1 = DTR on the Standard COM port, break-in on.',
        'Errors are written to zbm2cw_debug.log in the settings folder.',
    ]),
]


class HelpWindow:
    def __init__(self, root, app=None):
        w = self.w = tk.Toplevel(root)
        w.title(f'ZBM2 CW Tool {__version__} - Quick start')
        w.configure(bg=BG)
        w.geometry('820x620')
        t = tk.Text(w, bg='#000000', fg=FG, wrap='word', font=F(-16), relief='flat', padx=14, pady=10)
        t.pack(fill='both', expand=True)
        t.tag_configure('h', foreground=BG, background=ACC, font=F(-18))
        t.tag_configure('dim', foreground=DIM)
        for head, lines in QUICK_START:
            t.insert('end', f' {head} ', 'h')
            t.insert('end', '\n')
            for ln in lines:
                t.insert('end', '  * ' + ln + '\n')
            t.insert('end', '\n')
        t.insert('end', 'Hover over anything on the main screen for a tip.\n'
                        'Full manual: https://github.com/ko6ejv/zbm2-cw-tool#readme\n', 'dim')
        t.configure(state='disabled')
        bar = tk.Frame(w, bg=BG)
        bar.pack(fill='x', pady=6)
        ttk.Button(bar, text='Open full manual', command=lambda: __import__('webbrowser').open(
            'https://github.com/ko6ejv/zbm2-cw-tool#readme')).pack(side='left', padx=8)
        if app is not None:
            ttk.Button(bar, text='Check for updates', command=lambda: app.check_updates()).pack(side='left', padx=8)
        if app is not None:
            ttk.Button(bar, text='Take the tour', command=lambda: (w.destroy(), app.single('tour', lambda: TourWindow(app)))).pack(side='left', padx=8)
        ttk.Button(bar, text="What's new", command=lambda: app.single('whatsnew', lambda: WhatsNewWindow(root))
                   if app is not None else WhatsNewWindow(root)).pack(side='left', padx=8)
        ttk.Button(bar, text='Close', command=w.destroy).pack(side='right', padx=8)


def _changelog():
    for d in (RES, os.path.dirname(os.path.abspath(__file__))):
        try:
            with open(os.path.join(d, 'CHANGELOG.md'), encoding='utf-8') as f:
                return f.read()
        except OSError:
            pass
    return ''


class WhatsNewWindow:
    """Shown once after an update (and from HELP): CHANGELOG entries since the last version run."""
    def __init__(self, root, since=None):
        from updater import changes_since
        text = _changelog()
        items = changes_since(since, text) if since else changes_since('0', text)[:5]
        w = self.w = tk.Toplevel(root)
        w.title(f"What's new in ZBM2 CW Tool {__version__}")
        w.configure(bg=BG)
        w.geometry('720x480')
        w.transient(root)
        t = tk.Text(w, bg='#000000', fg=FG, wrap='word', font=F(-16), relief='flat', padx=14, pady=10)
        t.pack(fill='both', expand=True)
        t.tag_configure('h', foreground=BG, background=ACC, font=F(-18))
        t.tag_configure('b', foreground=ACC)
        if not items:
            t.insert('end', f'You are on {__version__}.\n')
        for v, body in items:
            t.insert('end', f' {v} ', 'h')
            t.insert('end', '\n')
            for ln in body.splitlines():
                ln = ln.strip()
                if not ln:
                    continue
                t.insert('end', '  * ' if ln.startswith(('- ', '* ')) else '  ')
                for i, part in enumerate(re.split(r'\*\*', ln.lstrip('-* '))):
                    t.insert('end', part, 'b' if i % 2 else ())
                t.insert('end', '\n')
            t.insert('end', '\n')
        t.configure(state='disabled')
        bar = tk.Frame(w, bg=BG)
        bar.pack(fill='x', pady=6)
        ttk.Button(bar, text='Full change log', command=lambda: __import__('webbrowser').open(
            'https://github.com/ko6ejv/zbm2-cw-tool/blob/main/CHANGELOG.md')).pack(side='left', padx=8)
        ttk.Button(bar, text='OK', command=w.destroy).pack(side='right', padx=8)
        w.focus_set()


def theme_picker(parent, app, label='SCREEN COLOUR:'):
    """A row of big buttons, each drawn in its own colour. Click = whole app repaints at once (saved)."""
    box = tk.Frame(parent, bg=BG)
    tk.Label(box, text=label + '  (click one - changes right away, change it any time in Rig Setup)',
             bg=BG, fg=FG, font=F(-16)).pack(anchor='w')
    row = tk.Frame(box, bg=BG)
    row.pack(anchor='w', pady=(4, 0))
    btns = {}

    def paint():
        for n, b in btns.items():
            t = THEMES[n]
            on = n == ui_theme.THEME
            b.config(bg=t['ACC'] if on else '#000000', fg='#000000' if on else t['FG'],
                     activebackground=t['ACC'], activeforeground='#000000',
                     highlightbackground=t['ACC'], highlightcolor=t['ACC'],
                     text=(' > ' + n + ' < ') if on else n)

    def pick(n):
        if set_theme(n, app.root):
            app.cfg['theme'] = n
            try:
                save_cfg(app.cfg)
            except Exception:
                pass
        paint()
    for n in THEMES:
        b = btns[n] = tk.Button(row, font=F(-16), relief='flat', bd=0, highlightthickness=2,
                                padx=8, pady=4, cursor='hand2', command=lambda n=n: pick(n))
        b.pack(side='left', padx=3)
        b._zb_fixed = True
    paint()
    return box


class SetupWizard:
    """Plain-English first-run setup for brand-new CW operators."""
    STEPS = ['You', 'Your gear', 'Connect', 'Listen test', 'Transmit test', 'Extras', 'Done']

    def __init__(self, app):
        self.app = app
        self.c = dict(app.cfg)
        w = self.w = tk.Toplevel(app.root)
        w.title('Setup Wizard - ZBM2 CW Tool')
        w.configure(bg=BG)
        sw, sh = w.winfo_screenwidth(), w.winfo_screenheight()
        w.geometry(f'{min(840, sw)}x{min(720, sh - 70)}+{max(0, (sw - 840) // 2)}+0')
        w.transient(app.root)
        w.grab_set()
        top = tk.Frame(w, bg=BG)
        top.pack(fill='x', padx=16, pady=(12, 0))
        try:
            tk.Label(top, image=app._logo, bg=BG).pack(side='left')
        except Exception:
            pass
        self.lbl_steps = tk.Label(top, bg=BG, fg=DIM, font=F(-16), justify='left', wraplength=640)
        self.lbl_steps.pack(side='left', padx=12)
        self.body = tk.Frame(w, bg=BG)
        self.body.pack(fill='both', expand=True, padx=20, pady=10)
        nav = tk.Frame(w, bg=BG)
        nav.pack(fill='x', padx=16, pady=12)
        self.btn_back = ttk.Button(nav, text='< BACK', command=self.back)
        self.btn_back.pack(side='left')
        ttk.Button(nav, text='Advanced setup...', command=self._advanced).pack(side='left', padx=8)
        self.btn_next = ttk.Button(nav, text='NEXT >', style='Send.TButton', command=self.next)
        self.btn_next.pack(side='right')
        self.v = {}
        self.step = 0
        self._polling = False
        w.protocol('WM_DELETE_WINDOW', self.close)
        self.show()

    # ---------- helpers ----------
    def h1(self, t):
        tk.Label(self.body, text=f' {t.upper()} ', bg=ACC, fg=BG, font=F(-16), wraplength=760,
                 justify='left').pack(anchor='w', pady=(0, 10))

    def p(self, t, fg=None, size=10):
        tk.Label(self.body, text=t, bg=BG, fg=fg or DIM, font=F(-16), justify='left',
                 wraplength=700).pack(anchor='w', pady=(2, 6))

    def field(self, key, label, hint='', width=20, values=None):
        if getattr(self.app, 'compact', False):
            width = min(width, 26)           # leave room for the hint on small screens
        r = tk.Frame(self.body, bg=BG)
        r.pack(fill='x', pady=4)
        tk.Label(r, text=label, bg=BG, fg=FG, width=22, anchor='w', font=F(-16)).pack(side='left')
        var = self.v.get(key) or tk.StringVar(value=str(self.c.get(key, '')))
        self.v[key] = var
        if values is not None:
            wdg = ttk.Combobox(r, textvariable=var, values=values, width=width, state='readonly')
        else:
            wdg = tk.Entry(r, textvariable=var, bg=PANEL, fg=FG, insertbackground=FG, relief='flat',
                           width=width, font=F(-16), show='*' if 'pass' in key else '')
        wdg.pack(side='left', ipady=3)
        if hint:
            tk.Label(r, text=hint, bg=BG, fg=DIM, font=F(-16)).pack(side='left', padx=8)
        return wdg

    def _sync(self):
        for k, var in self.v.items():
            val = var.get()
            if isinstance(val, bool):
                pass
            elif k in ('call', 'grid', 'name', 'qth'):
                val = val.strip().upper()
            elif k.endswith('port') and k != 'rigctld_port':
                val = val.split('  ')[0].strip()
            elif k in ('cat_baud', 'rigctld_port', 'tx_drive'):
                val = int(val)
            self.c[k] = val

    def _install_hamlib(self, btn):
        import threading
        import hamlibupd
        btn.state(['disabled'])
        say = lambda m: self.app._ui(lambda: self.lbl_hl.config(text=m))

        def work():
            try:
                _v, bindir = hamlibupd.update(say)
            except Exception as e:
                msg = str(e)
                self.app._ui(lambda: (btn.state(['!disabled']), self.lbl_hl.config(text=msg, fg=TX)))
                return
            self.app._ui(lambda: (self.c.__setitem__('hamlib_dir', bindir), self._sync(), self.show()))
        threading.Thread(target=work, daemon=True, name='hamlib-update').start()

    def show(self):
        self._polling = False
        for wdg in self.body.winfo_children():
            wdg.destroy()
        self.lbl_steps.config(text='  '.join((f'[{i + 1}]' if i == self.step else f' {i + 1} ') + s
                                             for i, s in enumerate(self.STEPS)))
        self.btn_back.config(state='normal' if self.step else 'disabled')
        self.btn_next.config(text='FINISH' if self.step == len(self.STEPS) - 1 else 'NEXT >',
                             state='normal')
        getattr(self, f'step{self.step}')()

    def back(self):
        self._sync()
        self.step -= 1
        self.show()

    def next(self):
        self._sync()
        err = getattr(self, f'check{self.step}', lambda: None)()
        if err:
            messagebox.showwarning('One more thing', err, parent=self.w)
            return
        if self.step == len(self.STEPS) - 1:
            return self.finish()
        if self.step == 2:
            self._apply_live()
        self.step += 1
        self.show()

    def _apply_live(self):
        a = self.app
        self.c['theme'] = ui_theme.THEME
        a.cfg.update(self.c)
        a._apply_tx_backend()
        a.start_audio()
        a._refresh_station()

    def _advanced(self):
        self._sync()
        self._apply_live()
        self.close()
        self.app.single('settings', lambda: SettingsDialog(self.app))

    def close(self):
        self._polling = False
        self.w.destroy()

    # ---------- step 0: you ----------
    def step0(self):
        self.h1('Welcome! Let\'s get you on CW.')
        theme_picker(self.body, self.app).pack(anchor='w', pady=(0, 8))
        self.p('This program listens to your radio, turns the beeps into letters, and writes your next '
               'reply for you. You press F1 and it sends it - at the same speed the other person is using. '
               'First, a few things about you. These go out in your messages.', FG, 11)
        self.field('call', 'Your callsign', 'e.g. KO6EJV')
        self.field('name', 'Your first name', 'what other hams will call you')
        self.field('qth', 'Your town', 'e.g. LA MESA CA')
        self.field('grid', 'Grid square', '4 or 6 characters, e.g. DM12 or DM12LS')
        self.field('license_class', 'License class', 'we won\'t let you transmit outside it',
                   18, Q.LICENSE_CLASSES)
        self.p('Don\'t know your grid square? Look up your callsign on qrz.com - it\'s listed on your page. '
               'It\'s just a short code for where you are on the map.')
        ttk.Button(self.body, text='EMERGENCY - I have no callsign', style='Stop.TButton',
                   command=self._emergency).pack(anchor='w', pady=(14, 0))
        self.p('For the immediate safety of life or property (FCC 97.403 / 97.405): skips the callsign '
               'and goes straight to connecting the radio.', DIM)

    def _emergency(self):
        if not self.app.cfg.get('emergency'):
            self.app._toggle_emergency()
        if self.app.cfg.get('emergency'):
            self.c['emergency'] = True
            self.next()

    def check0(self):
        if self.app.cfg.get('emergency') and not self.c.get('call'):
            return None                                # emergency: no callsign needed
        if not re.fullmatch(r'(?:[A-Z0-9]{1,4}/)?[A-Z0-9]{1,3}\d[A-Z]{1,4}(?:/[A-Z0-9]{1,4})?', self.c['call']):
            return 'That callsign doesn\'t look right. Example: KO6EJV'
        if self.c['grid'] and not re.fullmatch(r'[A-R]{2}\d{2}(?:[A-X]{2})?', self.c['grid']):
            return 'Grid squares look like DM12 or DM12LS (two letters, two numbers, optional two letters).'

    # ---------- step 1: gear ----------
    def step1(self):
        import radios as RAD
        self.h1('What radio do you have?')
        r = tk.Frame(self.body, bg=BG)
        r.pack(fill='x', pady=(0, 6))
        tk.Label(r, text='Your radio', bg=BG, fg=FG, width=22, anchor='w', font=F(-16)).pack(side='left')
        self.v_radio = getattr(self, 'v_radio', tk.StringVar(value=self.c.get('radio') or RAD.OTHER))
        cbr = ttk.Combobox(r, textvariable=self.v_radio, values=list(RAD.RADIOS) + [RAD.OTHER], width=28,
                           state='readonly')
        cbr.pack(side='left')
        self.v_prof = getattr(self, 'v_prof', tk.StringVar(value=self.c.get('profile') or 'usbrig'))
        cbr.bind('<<ComboboxSelected>>', lambda e: self.v_prof.set(
            RAD.RADIOS.get(self.v_radio.get(), {}).get('profile', self.v_prof.get())))
        self.p('Listed radios get their settings filled in for you. Not listed? Pick "Other" and the '
               'connection type below that sounds most like yours. You can change it later.', FG, 11)
        for key, pr in PROFILES.items():
            f = tk.Frame(self.body, bg=PANEL)
            f.pack(fill='x', pady=4)
            tk.Radiobutton(f, variable=self.v_prof, value=key, text=pr['title'], bg=PANEL, fg=FG,
                           selectcolor=BG, activebackground=PANEL, activeforeground=ACC,
                           font=F(-16), anchor='w').pack(fill='x', padx=8, pady=(6, 0))
            tk.Label(f, text=pr['sub'], bg=PANEL, fg=DIM, justify='left',
                     font=F(-16)).pack(anchor='w', padx=34, pady=(0, 6))

    def check1(self):
        import radios as RAD
        key = self.v_prof.get()
        rad = self.v_radio.get() if hasattr(self, 'v_radio') else RAD.OTHER
        if rad in RAD.RADIOS and (self.c.get('radio') != rad or self.c.get('profile') != key):
            r = RAD.apply_radio(self.c, rad, apply_profile)
            if r.get('profile') != key:              # user overrode the connection type
                apply_profile(self.c, key)
            hint = r.get('audio_hint')
            if r.get('digirig_audio'):
                hint = RC.find_digirig()[1] or hint
            if hint:
                i, o = find_dev_like(hint, 'input'), find_dev_like(hint, 'output')
                if i:
                    self.c['audio_in'] = i
                if o:
                    self.c['audio_out'] = o
            for k in list(self.v):
                if k not in ('call', 'name', 'qth', 'grid'):
                    del self.v[k]
        elif self.c.get('profile') != key or (rad == RAD.OTHER and self.c.get('radio')):
            self.c['radio'] = ''
            apply_profile(self.c, key)
            for k in list(self.v):            # re-read fields from new profile values
                if k not in ('call', 'name', 'qth', 'grid'):
                    del self.v[k]

    # ---------- step 2: connect ----------
    def step2(self):
        import radios as RAD
        import hamlibupd
        prof = self.c.get('profile')
        if prof == 'mic':
            return self._step2_mic()
        if prof == 'sdr':
            return self._step2_sdr()
        self.h1('Plug everything in')
        rad = RAD.RADIOS.get(self.c.get('radio') or '')
        if rad:
            self.p(f'{self.c["radio"]}: ' + rad['note'], ACC, 11)
            need = rad.get('min_hamlib')
            have = hamlibupd.installed_version(RC.find_hamlib_bin(self.c.get('hamlib_dir', '')))
            if need and have and hamlibupd.vtuple(have) < hamlibupd.vtuple(need):
                self.p(f'[!!] Your Hamlib is {have}; this radio needs {need} or newer.', TX, 11)
                self.lbl_hl = tk.Label(self.body, text='', bg=BG, fg=ACC, font=F(-16), anchor='w')
                bu = ttk.Button(self.body, text='Update Hamlib now', command=lambda: self._install_hamlib(bu))
                bu.pack(anchor='w', pady=4)
                self.lbl_hl.pack(anchor='w')
        ports = [f'{p}  {d}' for p, d in RC.list_com_ports()]
        ins, outs = dev_labels('input'), dev_labels('output')
        if prof in ('digirig_hf', 'digirig_ht'):
            com, _ = RC.find_digirig()
            self.p(('[OK] Found your DigiRig on ' + com) if com else
                   '[!!] DigiRig not found. Plug it in (USB), wait 10 seconds, then press Refresh. '
                   'If it never shows up, install the "CP210x" driver from digirig.net.',
                   RX if com else TX, 11)
        if prof == 'rigctld':
            self.p('If rigctld is already running we use it. If not, we start it with the settings below.', DIM, 11)
        if prof in ('usbrig', 'rigctld'):
            bindir = RC.find_hamlib_bin(self.c.get('hamlib_dir', ''))
            if not bindir:
                self.p('[!!] Hamlib isn\'t installed. It\'s the free radio-control program most ham software uses. '
                       'Press Install Hamlib now (downloads the official release, about 3 MB on Windows; on Linux '
                       'it is built, about 15 minutes on a Raspberry Pi).', TX, 11)
                self.lbl_hl = tk.Label(self.body, text='', bg=BG, fg=ACC, font=F(-16), anchor='w')
                bi = ttk.Button(self.body, text='Install Hamlib now', command=lambda: self._install_hamlib(bi))
                bi.pack(anchor='w', pady=4)
                self.lbl_hl.pack(anchor='w')
            else:
                self.c['hamlib_dir'] = bindir
                models = RC.list_hamlib_models(bindir)
                self._models = models
                labels = [f'{m[1]} {m[2]}   (#{m[0]})' for m in models]
                cur = next((l for l, m in zip(labels, models) if m[0] == int(self.c['rig_model'])), '')
                r = tk.Frame(self.body, bg=BG)
                r.pack(fill='x', pady=4)
                tk.Label(r, text='Your radio', bg=BG, fg=FG, width=22, anchor='w',
                         font=F(-16)).pack(side='left')
                self.v_find = tk.StringVar()
                ef = tk.Entry(r, textvariable=self.v_find, bg=PANEL, fg=FG, insertbackground=FG,
                              relief='flat', width=10, font=F(-16))
                ef.pack(side='left', ipady=3)
                self.v_model = tk.StringVar(value=cur)
                cb = ttk.Combobox(r, textvariable=self.v_model, values=labels, width=36, state='readonly')
                cb.pack(side='left', padx=6)

                def filt(_e=None):
                    q = self.v_find.get().lower()
                    vals = [l for l in labels if q in l.lower()]
                    cb['values'] = vals
                    if vals:
                        self.v_model.set(vals[0])
                ef.bind('<KeyRelease>', filt)
                tk.Label(self.body, text='Type part of the model (FTX, 991, 7300) to search.', bg=BG, fg=DIM,
                         font=F(-16)).pack(anchor='w', padx=4)
            self.field('cat_port', 'Radio\'s COM port', 'Yaesu shows two: pick "Enhanced"', 40, ports)
            self.field('cat_baud', 'Speed (baud)', 'must match the radio\'s CAT RATE menu', 10,
                       ['4800', '9600', '19200', '38400', '115200'])
        if self.c.get('key_method') == 'serial':
            self.field('key_port', 'CW keying COM port', 'Yaesu: pick "Standard" (the other one)', 40, ports)
        if prof == 'digirig_hf':
            self.field('cat_port', 'DigiRig COM port', '', 40, ports)
            self.field('cat_baud', 'Speed (baud)', 'must match the radio\'s CAT RATE menu (FT-857: 4800/9600)',
                       10, ['4800', '9600', '19200', '38400'])
            self.p('Radio model is set on the Advanced setup page (Radio / CAT tab) - default works for testing.')
        if prof == 'digirig_ht':
            self.field('ptt_port', 'DigiRig COM port', 'PTT uses this', 40, ports)
        if prof == 'rigctld':
            self.field('rigctld_host', 'rigctld computer', 'usually 127.0.0.1 (this PC)')
            self.field('rigctld_port', 'rigctld port', 'usually 4532')
        self.field('audio_in', 'Sound from radio', 'radio -> PC', 48, ins)
        self.field('audio_out', 'Sound to radio', 'PC -> radio (for tone CW)', 48, outs)
        self.p('Tip: the radio\'s sound card is usually called "USB Audio CODEC" (Yaesu / Icom) or '
               '"USB PnP Sound Device" (DigiRig). Pick the [MME] one if unsure. Pro tip: rename them in '
               'Windows Sound settings to short names like FTXmic / FTXspk so they\'re easy to spot.')
        ttk.Button(self.body, text='Refresh', command=lambda: (self._sync(), self.show())).pack(anchor='w')

    def _step2_mic(self):
        self.h1('No cable: listen through the microphone')
        self.p('1.  Put the radio\'s speaker near this computer\'s microphone (a foot away is plenty).\n'
               '2.  Turn the radio up to a normal listening level. Use a narrow CW filter if it has one.\n'
               '3.  Turn the radio\'s SIDETONE on, so the app hears what YOU send as well.\n'
               '4.  Send with your own key or paddle. The app types out both sides, fills in their '
               'name / report / QTH, and logs the contact. It never transmits.', FG, 11)
        self.field('audio_in', 'Microphone', 'blank = default mic', 36, [''] + dev_labels('input'))
        self.p('Your own sending is spotted by "DE ' + (self.c.get('call') or 'YOURCALL') + '": everything '
               'from there to your K / KN / BK shows in red as YOUR over. Got a cable later? Run the wizard '
               'again and pick your radio.', DIM)

    def _step2_sdr(self):
        import field as FLD
        self.h1('RTL-SDR: the SDR is your receiver')
        if FLD.rtl_available():
            self.p('[OK] rtl_fm found. Plug in the dongle (the uConsole AIO SDR is already inside). '
                   'HF uses direct sampling, so an HF antenna on the SDR port hears 40 m / 20 m CW.', FG, 11)
        else:
            self.p('[!!] rtl_fm is not installed. On the uConsole: hconsole --only sdr   '
                   '(other Linux: sudo apt install rtl-sdr). Then run this wizard again.', TX, 11)
        f = int(self.c.get('sdr_freq') or 0) or 7_030_000
        self.v.setdefault('sdr_mhz', tk.StringVar(value=f'{f / 1e6:.4f}'))
        self.field('sdr_mhz', 'Start on (MHz)', 'e.g. 7.030 or 14.050', 12)
        self.field('sdr_gain', 'Gain (dB)', 'blank = auto', 6)
        self.p('Receive only: the app copies, explains and logs what it hears, but never keys anything. '
               'Answer with your own radio and key. Close SDR++ / Gqrx first - only one program can use '
               'the SDR at a time.', DIM)

    def check2(self):
        if self.c.get('profile') == 'mic':
            return None                              # blank mic = system default
        if self.c.get('profile') == 'sdr':
            import field as FLD
            raw = str(self.c.pop('sdr_mhz', '') or '').strip()
            try:
                mhz = float(raw) if raw else 7.030
            except ValueError:
                return 'Type the start frequency in MHz, like 7.030'
            if not 0.5 <= mhz <= 1766:
                return 'The RTL-SDR tunes about 0.5 - 1766 MHz. Try 7.030 for 40 m CW.'
            self.c['sdr_freq'] = int(round(mhz * 1e6))
            self.c['sdr_gain'] = str(self.c.get('sdr_gain', '')).strip()
            if not FLD.rtl_available():
                return 'rtl_fm is not installed yet (uConsole: hconsole --only sdr).'
            return None
        if hasattr(self, 'v_model') and self.v_model.get():
            m = re.search(r'#(\d+)\)', self.v_model.get())
            if m:
                self.c['rig_model'] = int(m.group(1))
                self.c['rig_model_name'] = self.v_model.get().split('   (#')[0]
        if self.c.get('key_method') == 'serial' and self.c.get('key_port') and \
                self.c.get('key_port') == self.c.get('cat_port') and self.c.get('profile') == 'usbrig':
            return ('CW keying needs the radio\'s OTHER COM port (Yaesu: "Standard"), not the CAT one '
                    '("Enhanced").')
        if not self.c.get('audio_in'):
            return 'Pick the sound card that carries audio FROM your radio.'
        if self.c['key_method'] == 'audio' and not self.c.get('audio_out'):
            return 'Pick the sound card that sends audio TO your radio.'

    # ---------- step 3: listen ----------
    def step3(self):
        ht = self.c.get('profile') == 'digirig_ht'
        self.h1('Listen test')
        if self.c.get('profile') == 'sdr':
            self.p('Tune with the BAND list or type a frequency: CW lives at 7.030-7.050 MHz and '
                   '14.030-14.060 MHz. W1AW sends code practice on a schedule (arrl.org -> W1AW). '
                   'No signal? Check the antenna on the SDR port and try gain 30-40.', FG, 11)
        elif ht:
            self.p('Turn the HT\'s volume to about half. Have a friend send tone CW on a simplex frequency, '
                   'or play a CW practice recording near the radio.', FG, 11)
        else:
            self.p('Put the radio in CW mode and tune to where CW lives: 7.030-7.050 MHz or 14.030-14.060 MHz. '
                   'W1AW sends code practice on a schedule (arrl.org -> W1AW). Turn off any noise blanker '
                   'for now.', FG, 11)
        self.p('The bar should sit in the GREEN middle. If it says CLIP, turn the level down in '
               'Windows Sound settings (or the radio\'s USB OUT level menu). If it says low, turn it up.')
        self.cv = tk.Canvas(self.body, width=600, height=26, bg='#000000', highlightthickness=0)
        self.cv.pack(anchor='w', pady=6)
        self.lbl_l = tk.Label(self.body, text='', bg=BG, fg=FG, font=F(-16))
        self.lbl_l.pack(anchor='w')
        ttk.Button(self.body, text='Open Windows Sound settings',
                   command=lambda: os.system('start mmsys.cpl') if os.name == 'nt' else None).pack(anchor='w', pady=4)
        tk.Label(self.body, text='What we\'re hearing:', bg=BG, fg=DIM).pack(anchor='w', pady=(10, 0))
        self.lbl_rx = tk.Label(self.body, text='', bg='#000000', fg=RX, font=F(-24),
                               anchor='w', width=60, height=3, justify='left', wraplength=680)
        self.lbl_rx.pack(anchor='w')
        self.lbl_w = tk.Label(self.body, text='', bg=BG, fg=ACC, font=F(-16))
        self.lbl_w.pack(anchor='w', pady=4)
        self.app.last_rx = ''
        self._polling = True
        self._poll_listen()

    def _poll_listen(self):
        if not self._polling or not self.w.winfo_exists():
            return
        rms, pk = getattr(self.app, 'last_level', (-90, -90))
        frac = min(1, max(0, (rms + 70) / 70))
        ok = -45 <= rms and pk < -1
        col = TX if pk >= -1 else RX if ok else LOW
        self.cv.delete('all')
        x1, x2 = (25 / 70) * 600, (60 / 70) * 600
        self.cv.create_rectangle(x1, 0, x2, 26, fill=HOVER, width=0)
        self.cv.create_rectangle(0, 4, frac * 600, 22, fill=col, width=0)
        self.lbl_l.config(text='CLIP - turn it DOWN' if pk >= -1 else 'Good level [OK]' if ok
                          else 'Too low - turn it UP (or nothing connected?)', fg=col if col != LOW else FG)
        self.lbl_rx.config(text=getattr(self.app, 'last_rx', '')[-120:])
        d = self.app.decoder
        if d and d.locked:
            self.lbl_w.config(text=f'Copying at about {d.wpm:.0f} WPM, tone {d.tone:.0f} Hz [OK]')
        self.w.after(100, self._poll_listen)

    # ---------- step 4: transmit ----------
    def step4(self):
        if self.c.get('expert_mode'):
            self.h1('Transmit test - not needed')
            self.p('You send with your own key or paddle, so the app never keys the radio. '
                   'Nothing to test here: press NEXT.', FG, 11)
            return
        self.h1('Transmit test')
        km = self.c['key_method']
        self.p('This makes your radio transmit. Before you press anything:', FG, 11)
        self.p('  *  Antenna (or a dummy load) is connected.\n'
               '  *  You\'re on a frequency your license allows, in the CW part of the band (or a simplex '
               'channel on an HT).\n'
               '  *  Listen first and send "QRL?" - make sure nobody is using it.', FG, 11)
        self.v_ok = tk.BooleanVar(value=False)
        tk.Checkbutton(self.body, text='Yes - antenna connected and the frequency is clear', variable=self.v_ok,
                       bg=BG, fg=ACC, selectcolor=BG, activebackground=BG, font=F(-16),
                       command=self._ok_changed).pack(anchor='w', pady=6)
        r = tk.Frame(self.body, bg=BG)
        r.pack(anchor='w', pady=6)
        self.b_test = ttk.Button(r, text=f'Send test:  VVV DE {self.c["call"]}', style='Send.TButton',
                                 command=self._send_test, state='disabled')
        self.b_test.pack(side='left')
        self.b_tune = ttk.Button(r, text='Tune (steady tone 10 s)', command=self._tune, state='disabled')
        if km == 'audio':
            self.b_tune.pack(side='left', padx=8)
        ttk.Button(r, text='STOP', style='Stop.TButton', command=self.app.tx.stop).pack(side='left', padx=8)
        if km == 'audio':
            self.p('Tone CW: start with Tune. Slide "Drive" until power is full and the radio\'s ALC shows '
                   'nothing (HF), or until a friend says it sounds clean (HT). Then Send test.')
            self.v['tx_drive'] = self.v.get('tx_drive') or tk.IntVar(value=int(self.c['tx_drive']))
            rr = tk.Frame(self.body, bg=BG)
            rr.pack(anchor='w')
            tk.Label(rr, text='Drive', bg=BG, fg=FG, font=F(-16)).pack(side='left')
            tk.Scale(rr, from_=0, to=100, orient='horizontal', variable=self.v['tx_drive'], length=320,
                     bg=BG, fg=FG, troughcolor=PANEL, highlightthickness=0,
                     command=lambda _v: self._live_drive()).pack(side='left', padx=8)
        else:
            self.p('The radio\'s own keyer sends this. Turn break-in (BK-IN) ON so it transmits by itself. '
                   'If you get "rig rejected send_morse", open Advanced setup -> CW Keying and choose '
                   'Serial or Audio.')
        self.lbl_tx = tk.Label(self.body, text='', bg=BG, fg=TX, font=F(-16))
        self.lbl_tx.pack(anchor='w', pady=6)

    def _ok_changed(self):
        st = 'normal' if self.v_ok.get() else 'disabled'
        self.b_test.config(state=st)
        self.b_tune.config(state=st)

    def _live_drive(self):
        self.app.cfg['tx_drive'] = int(self.v['tx_drive'].get())
        self.app.tx.cfg['tx_drive'] = self.app.cfg['tx_drive']

    def _send_test(self):
        self._sync()
        self._apply_live()
        if not self.app.eng.check_tx()[0]:
            self.lbl_tx.config(text='Not sent - see the message on the main screen (frequency / license guard).')
            return
        self.app.tx.wpm = 15
        self.app.tx.tone = self.app.v_tone.get()
        self.app.tx.send(f'VVV DE {self.c["call"]}')
        self.lbl_tx.config(text='Sending at 15 WPM... listen for it / watch the TX light.')

    def _tune(self):
        self._sync()
        self._apply_live()
        if self.app.tx.busy.is_set() or not self.app.eng.check_tx()[0]:
            self.lbl_tx.config(text='Not sent - see the message on the main screen (frequency / license guard).')
            return
        self.app.tx.tone = self.app.v_tone.get()
        self.app.tx.tune(10)

    # ---------- step 5: extras (all optional) ----------
    def step5(self):
        self.h1('Extras (all optional - skip if you like)')
        self.p('Callsign lookups fill in the other station\'s name and location before they even send it.',
               FG, 11)
        self.field('qrz_user', 'QRZ username', 'needs a QRZ XML subscription for full data')
        self.field('qrz_pass', 'QRZ password')
        self.field('hamqth_user', 'HamQTH username', 'free alternative - hamqth.com')
        self.field('hamqth_pass', 'HamQTH password')
        self.p('Logbook of the World: install TrustedQSL (TQSL) from the ARRL and set up your certificate. '
               'Then the LOG tab can upload your contacts with one click.', FG, 11)
        self.field('lotw_user', 'LoTW username')
        self.field('lotw_pass', 'LoTW password')
        self.field('tqsl_location', 'TQSL station location', 'the name you gave it inside TQSL')
        self.p('Morse earcons: every sound this program makes is a real CW letter (K = your turn, '
               'R = sent, TU = logged). You\'ll learn them without trying.', FG, 11)
        self.v['earcons_on'] = self.v.get('earcons_on') or tk.BooleanVar(value=self.c.get('earcons_on', True))
        tk.Checkbutton(self.body, text='Yes, play Morse earcons', variable=self.v['earcons_on'], bg=BG, fg=ACC,
                       selectcolor=BG, activebackground=BG, font=F(-16)).pack(anchor='w')

    # ---------- step 6: done ----------
    def step6(self):
        self.h1('You\'re set up! Here\'s how a contact goes:')
        for t in [
            '1.  Listen. Letters appear in the big window. Their speed shows as THEIR SPEED at the top.',
            '2.  When someone sends CQ (= "anyone want to talk?"), the NEXT box fills in your answer. '
            'Press F1 to send it.',
            '3.  When they reply, their name, signal report and location fill in on the right. '
            'NEXT becomes your report - press F1 again.',
            '4.  When they say 73 (= "best regards"), NEXT becomes your goodbye. F1. Then Ctrl+L to log it.',
            '',
            'Anything wrong? Press Esc to stop transmitting instantly.',
            'Want them to slow down? Press F7 (QRS = "please send slower") or set the +/- speed box to -3.',
            'You can always edit the NEXT box before pressing F1.',
            'Not sure what the shorthand means? The PLAIN ENGLISH box translates everything they send, '
            'and MEANS> under the NEXT box tells you what you are about to send.',
            'More tabs: CHAT (old-school chat room over CW), CONTEST (one key per exchange), '
            'PRACTICE (key it yourself and get your fist graded), LOG (QRZ + LoTW uploads).',
            'Nervous? Click SIM (top right) or PRACTICE > Practice QSO: simulated stations answer you through '
            'your speakers and NOTHING goes on the air. Make a few practice contacts first!',
            'Technicians: your HF CW spots are 3.525-3.600, 7.025-7.125, 21.025-21.200 and 28.000-28.500 MHz. '
            'The app blocks TX outside your privileges when it can read the radio\'s frequency.',
        ]:
            self.p(t, FG if t[:1].isdigit() else ACC, 11)

    def finish(self):
        self.c['setup_done'] = True
        self.c['emergency'] = self.app.cfg.get('emergency', False)
        self.c['theme'] = ui_theme.THEME
        self.app.cfg.update(self.c)
        save_cfg(self.app.cfg)
        self.app._apply_tx_backend()
        self.app.start_audio()
        self.app._refresh_station()
        self.app._refresh_suggestion(force=True)
        self.close()
        if not self.app.cfg.get('tour_done'):
            self.app.root.after(600, lambda: self.app.single('tour', lambda: TourWindow(self.app)))


class TourWindow:
    """Quick guided tour: one screen area at a time, outlined in amber. Skip any time."""

    def steps(self):
        a = self.app
        return [
            (a.lbl_freq, 'Your radio', 'This big number is the frequency your radio is on. '
             'Pick a band in the BAND list (top right) and the radio jumps to the start of your CW privileges.'),
            (a.spec, 'Who is out there', 'Every bump is a signal. Click one to listen to that station. '
             'Their callsign appears above the bump once we have copied it in full.'),
            (a._meter, 'How fast', 'THEIR SPEED is how fast they send. With "Match their speed" ticked, '
             'you answer at the same speed. QRM / QSB here means interference or fading.'),
            (a._heard_box, 'Who you are listening to', 'The station we are locked on: callsign, tone and speed.'),
            (a.txt, 'What they send', 'Their Morse, typed out letter by letter as it comes in.'),
            (a.engf, 'What it means', 'PLAIN ENGLISH explains the shorthand: "5NN" = "your signal is perfect", '
             '"73" = "best wishes".'),
            (a._right, 'About them', 'Callsign, signal report, name and location fill in by themselves. '
             'Click a box to fix anything.'),
            (a._sug, 'Your reply', 'NEXT is the reply we suggest. Press F1 (or SEND) to send it. '
             'Esc stops sending immediately.'),
            (a._qso_btns, 'Save the contact', 'When you are done, press LOG (Ctrl+L). NEW starts the next contact.'),
            (a.btn_help, 'Help is always here', 'HELP has a one-page guide. Hover the mouse over anything for a '
             'short explanation. Try SIM first: practice stations answer you and nothing goes on the air.'),
        ]

    def __init__(self, app):
        self.app, self.i = app, 0
        self.st = self.steps()
        r = app.root
        self.frame = []
        for _ in range(4):                       # amber outline around the step's area
            t = tk.Toplevel(r)
            t.overrideredirect(True)
            t.configure(bg=ACC)
            try:
                t.attributes('-topmost', True)
            except tk.TclError:
                pass
            self.frame.append(t)
        w = self.w = tk.Toplevel(r)
        w.title('Quick tour - ZBM2 CW Tool')
        w.configure(bg=BG, highlightthickness=3, highlightbackground=ACC)
        w.transient(r)
        try:
            w.attributes('-topmost', True)
        except tk.TclError:
            pass
        self.l_n = tk.Label(w, bg=BG, fg=DIM, font=F(-16), anchor='w')
        self.l_n.pack(fill='x', padx=16, pady=(12, 0))
        self.l_h = tk.Label(w, bg=ACC, fg=BG, font=F(-24), anchor='w', padx=8)
        self.l_h.pack(fill='x', padx=16, pady=(4, 8))
        self.l_t = tk.Label(w, bg=BG, fg=FG, font=F(-20), justify='left', anchor='w', wraplength=560)
        self.l_t.pack(fill='x', padx=16)
        bar = tk.Frame(w, bg=BG)
        bar.pack(fill='x', padx=16, pady=14)
        self.v_never = tk.BooleanVar(value=True)
        ttk.Checkbutton(bar, text="Don't show again", variable=self.v_never).pack(side='left')
        ttk.Button(bar, text='Skip tour', command=self.close).pack(side='left', padx=(16, 0))
        self.b_next = ttk.Button(bar, text='Next  >', style='Send.TButton', command=self.next)
        self.b_next.pack(side='right')
        self.b_back = ttk.Button(bar, text='<  Back', command=self.back)
        self.b_back.pack(side='right', padx=8)
        w.bind('<Right>', lambda e: self.next())
        w.bind('<Return>', lambda e: self.next())
        w.bind('<Left>', lambda e: self.back())
        w.bind('<Escape>', lambda e: self.close())
        w.protocol('WM_DELETE_WINDOW', self.close)
        self.app.nb.select(0)
        r.after(50, self.show)

    def show(self):
        try:
            if not self.w.winfo_exists():
                return
        except tk.TclError:
            return
        tgt, head, text = self.st[self.i]
        self.l_n.config(text=f'Quick tour  {self.i + 1} of {len(self.st)}   (Esc or Skip tour to close)')
        self.l_h.config(text=head)
        self.l_t.config(text=text, wraplength=int(560 * __import__('ui_theme').SCALE))
        self.b_back.state(['disabled'] if self.i == 0 else ['!disabled'])
        self.b_next.config(text='Done' if self.i == len(self.st) - 1 else 'Next  >')
        self.app.root.update_idletasks()
        try:
            x, y = tgt.winfo_rootx(), tgt.winfo_rooty()
            ww, hh = max(tgt.winfo_width(), 20), max(tgt.winfo_height(), 20)
        except tk.TclError:
            return
        b = 4
        for t, g in zip(self.frame, ((ww + 2 * b, b, x - b, y - b), (ww + 2 * b, b, x - b, y + hh),
                                     (b, hh, x - b, y), (b, hh, x + ww, y))):
            t.geometry(f'{g[0]}x{g[1]}+{g[2]}+{g[3]}')
            t.lift()
        # card beside the area: below it if there's room, else above
        self.w.update_idletasks()
        cw, ch = self.w.winfo_reqwidth(), self.w.winfo_reqheight()
        sw, sh = self.w.winfo_screenwidth(), self.w.winfo_screenheight()
        cx = min(max(0, x + ww // 2 - cw // 2), sw - cw)
        cy = y + hh + 16 if y + hh + 16 + ch < sh else max(0, y - ch - 16)
        if hh > sh * 0.5:                         # tall area: put the card inside it, centred
            cy = y + hh // 2 - ch // 2
        self.w.geometry(f'+{cx}+{cy}')
        self.w.lift()

    def next(self):
        if self.i >= len(self.st) - 1:
            return self.close()
        self.i += 1
        self.show()

    def back(self):
        if self.i:
            self.i -= 1
            self.show()

    def close(self):
        if self.v_never.get():
            self.app.cfg['tour_done'] = True
            try:
                save_cfg(self.app.cfg)
            except Exception:
                pass
        for t in self.frame + [self.w]:
            try:
                t.destroy()
            except tk.TclError:
                pass


def main():
    if os.name == 'nt':
        try:
            import ctypes
            ctypes.windll.shcore.SetProcessDpiAwareness(1)
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID('ZBM2.CWTool')
        except Exception:
            pass
    load_fonts()
    root = tk.Tk()
    App(root)
    root.mainloop()


if __name__ == '__main__':
    import main as _launcher           # boot screen + background loading
    _launcher.main()
