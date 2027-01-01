"""Screen smoke tests: start the real app (no radio, no sound card), open every window, push every
kind of engine event through the screen, click the new buttons. Catches the wiring bugs unit tests
can't (most bugs found live in Nov 2026 were here). Needs a display: CI runs it under xvfb.

    xvfb-run -a python -m pytest -q tests/test_ui.py
"""
import json
import os
import sys
import threading
import time
import types

import numpy as np
import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

tk = pytest.importorskip('tkinter')

# no sound card in CI: a stand-in sounddevice (audio input fails cleanly, the app shows the error)
_sd = types.ModuleType('sounddevice')
_sd.default = types.SimpleNamespace(device=(None, None))
_sd.query_devices = lambda *a, **k: []
_sd.query_hostapis = lambda *a, **k: []
_sd.play = lambda *a, **k: None
_sd.stop = lambda *a, **k: None
_sd.wait = lambda *a, **k: None


class _NoStream:
    def __init__(self, *a, **k):
        raise RuntimeError('no audio device (test)')


_sd.InputStream = _sd.OutputStream = _NoStream
sys.modules['sounddevice'] = _sd


def _display_ok():
    try:
        r = tk.Tk()
        r.destroy()
        return True
    except tk.TclError:
        return False


pytestmark = pytest.mark.skipif(not _display_ok(), reason='no display (run under xvfb-run)')


@pytest.fixture(params=['auto', 'compact'])
def app(request, tmp_path, monkeypatch):
    import config
    cfgp = tmp_path / 'config.json'
    json.dump({'setup_done': True, 'call': 'KO6EJV', 'license_class': 'General', 'cat_backend': 'none',
               'update_check': False, 'rbn_enable': False, 'layout': request.param, 'gt_enable': False,
               'data_dir': str(tmp_path / 'data'), 'log_path': str(tmp_path / 'log.adi')}, open(cfgp, 'w'))
    monkeypatch.setattr(config, 'CFG_PATH', str(cfgp))
    import app as A
    errors = []
    root = tk.Tk()
    root.report_callback_exception = lambda et, ev, tb: errors.append(ev)
    old_hook = sys.excepthook
    sys.excepthook = lambda et, ev, tb: errors.append(ev)
    monkeypatch.setattr(A.messagebox, 'askyesno', lambda *a, **k: False)
    monkeypatch.setattr(A.messagebox, 'showinfo', lambda *a, **k: None)
    monkeypatch.setattr(A.messagebox, 'showerror', lambda *a, **k: None)
    a = A.App(root)
    a._errors = errors
    pump(root, 0.5)
    yield a
    sys.excepthook = old_hook
    try:
        a.eng.shutdown()
        root.destroy()
    except Exception:
        pass


def pump(root, secs):
    t = time.time() + secs
    while time.time() < t:
        root.update()
        time.sleep(0.01)


def test_starts_and_events_flow(app):
    a, root = app, app.root
    q = a.ui_q
    fr = np.linspace(100, 2000, 600)
    db = -90 + 5 * np.random.rand(600)
    a.eng.rig_ok, a.eng.freq, a.eng.mode = True, 7030000, 'CW'
    for kind, val in [
        ('rig', None), ('spec', (fr, db, -40.0, -30.0)), ('meter', (5.0, 22.0, True, 700, False)),
        ('rx', 'CQ CQ DE W1AW W1AW K '), ('segment', 'CQ CQ DE W1AW W1AW K'),
        ('rxtext', ('CQ DE W1AW', 22.0)), ('elem', ('mark', 60.0, 60.0)), ('elem', ('space', 200.0, 60.0)),
        ('bandcond', {'bands': {'80m-40m': ('Fair', 'Good'), '30m-20m': ('Good', 'Fair'),
                                '17m-15m': ('Poor', 'Poor'), '12m-10m': ('Poor', 'Poor')},
                      'sfi': '87', 'k': '1', 'noise': 'S1', 'updated': 'now'}),
        ('txstart', 'W1AW DE KO6EJV'), ('txchar', 'W'), ('txchar', '1'), ('txchar', ' '), ('txdone', None),
        ('blocked', '7.0194 MHz is outside General CW privileges.'), ('status', ('hello', False)),
        ('flash', 'ZBM2'), ('buddy', 'W1AW'),
    ]:
        q.put((kind, val))
    pump(root, 1.5)
    assert not a._errors, a._errors
    assert '7.030' in a.lbl_freq.cget('text')
    assert a.v_band.get() == '40M'


def test_bad_event_does_not_stop_the_screen(app):
    a, root = app, app.root
    a.ui_q.put(('meter', 'garbage'))                  # would raise inside the handler
    a.ui_q.put(('rig', None))
    a.eng.rig_ok, a.eng.freq = True, 14040000
    pump(root, 0.6)
    a.ui_q.put(('rig', None))
    pump(root, 0.6)
    assert '14.040' in a.lbl_freq.cget('text')        # still updating after the bad one


def test_windows_open(app):
    import app as A
    a, root = app, app.root
    A.HelpWindow(root, a)
    A.SettingsDialog(a)
    A.SetupWizard(a)
    pump(root, 0.8)
    for w in root.winfo_children():
        if isinstance(w, tk.Toplevel):
            w.destroy()
    pump(root, 0.2)
    assert not a._errors, a._errors


def test_band_tune_update_buttons(app):
    a, root = app, app.root
    calls = []
    a.eng.qsy_band = lambda b: calls.append(b) or (14026000, True)
    a._qsy_band('20M')
    a.eng.tune_antenna = lambda: (False, 'no CAT tuner')
    a._tune()
    a._update_found({'version': '99.0.0', 'page': 'x', 'setup_url': None, 'setup_name': 'x.exe', 'size': 1}, True)
    pump(root, 1.0)
    assert calls == ['20M']
    assert a.btn_update.winfo_ismapped()
    c1 = a.btn_update.cget('bg')
    pump(root, 0.7)
    assert a.btn_update.cget('bg') != c1                       # it blinks
    assert not a._errors, a._errors


def test_tx_blocked_without_cat_reading(app):
    a = app
    a.cfg['cat_backend'] = 'hamlib_launch'
    a.eng.rig_ok = False
    assert not a.eng.check_tx()[0]
    a.cfg['cat_backend'] = 'none'
    assert a.eng.check_tx()[0]


def test_threads_survive(app):
    pump(app.root, 0.5)
    names = {t.name for t in threading.enumerate()}
    assert threading.main_thread().is_alive() and len(names) > 1


def test_spots_window_and_band_counts(app):
    import app as A
    import rbn
    a, root = app, app.root
    r = rbn.RBN('KO6EJV')
    r.feed('DX de W3OA-#:    7007.90  HA8RC          CW     4 dB  22 WPM  CQ      2001Z')
    a.eng.rbn = r
    a.ui_q.put(('rbn', r.counts()))
    tuned = []
    a.eng.qsy_freq = lambda hz: tuned.append(hz) or hz
    w = A.SpotsWindow(a, band='40M')
    pump(root, 0.8)
    rows = w.tv.get_children()
    assert len(rows) == 1
    w.tv.selection_set(rows[0])
    w.tune()
    pump(root, 0.5)
    assert tuned == [7007900]
    assert any('40M  1' == v for v in a.cb_band.cget('values'))
    w.w.destroy()
    assert not a._errors, a._errors


def test_whats_new_after_update(app):
    import app as A
    a, root = app, app.root
    pump(root, 1.6)                                  # startup check runs at 1.5 s
    tops = [w for w in root.winfo_children() if isinstance(w, tk.Toplevel)]
    assert any("What's new" in w.title() for w in tops)
    assert a.cfg['seen_version'] == A.__version__
    for w in tops:
        w.destroy()
    a._whats_new_check()                             # second start: nothing
    pump(root, 0.2)
    assert not [w for w in root.winfo_children() if isinstance(w, tk.Toplevel)]
    A.WhatsNewWindow(root)                           # HELP button path
    pump(root, 0.2)
    assert not a._errors, a._errors


def test_expert_mode_never_sends_but_logs(app):
    a, root = app, app.root
    a.cfg['expert_mode'] = True
    a.eng.cfg['expert_mode'] = True
    a._refresh_station()
    assert 'EXPERT' in a.lbl_station.cget('text')
    assert a.send('CQ CQ DE KO6EJV K') is False
    assert not a.eng.tx.busy.is_set()
    a.qso.expert = True
    a.qso.feed('KO6EJV DE W6XX W6XX K UR RST 579 NAME BOB KN ')
    a._push_fields()
    a.eng.freq = 7030000
    a.log_qso()
    pump(root, 0.3)
    assert 'LOGGED W6XX' in a.txt.get('1.0', 'end')
    assert not a._errors, a._errors


def test_one_window_per_kind(app):
    import app as A
    a, root = app, app.root
    for _ in range(3):
        a.single('spots', lambda: A.SpotsWindow(a))
        a.single('help', lambda: A.HelpWindow(root, a))
        a.open_settings()
        pump(root, 0.1)
    titles = [w.title() for w in root.winfo_children() if isinstance(w, tk.Toplevel)]
    assert sum('spots' in t for t in titles) == 1
    assert sum('Quick start' in t for t in titles) == 1
    s = a._wins['spots']
    s.w.destroy()
    pump(root, 0.1)
    assert a.single('spots', lambda: A.SpotsWindow(a)) is not s     # reopens after close
    assert not a._errors, a._errors


def test_layout_conditions_and_heard(app):
    from alerts import Alert
    a, root = app, app.root
    before = a.txt.get('1.0', 'end')
    a.show_alert(Alert(code='QRM', plain='x', action='ask', reply='SRI QRM PSE RPT'))
    a.show_alert(Alert(code='QSB', plain='x', action='ask', reply='QSB PSE RPT'))
    pump(root, 0.2)
    assert a.txt.get('1.0', 'end') == before              # no [*** QRM ***] in the copy
    assert a.lbl_rxcond.cget('text') == 'QRM QSB'
    assert not a.banner.winfo_ismapped()
    a.clear_banner('QRM')
    assert a.lbl_rxcond.cget('text') == 'QSB'
    # half-copied calls never show; a full call shows after 3 updates
    rows = [(712.0, 'DSE', 37, 10, 'DSE DSE', 1), (650.0, 'W6XX', 22, 12, 'CQ DE W6XX', 2)]
    assert [r[1] for r in a._stable_calls(rows)] == ['', '']
    a._stable_calls(rows)
    assert [r[1] for r in a._stable_calls(rows)] == ['', 'W6XX']
    a.qso._new_partner('W6XX')
    a._refresh_info()
    assert a.lbl_heard.cget('text').startswith('W6XX  @ ')
    assert a.ptxt.winfo_height() > 40 and a.txt.winfo_height() > 40
    assert not a._errors, a._errors


def test_tour_steps_and_skip(app):
    import app as A
    a, root = app, app.root
    t = a.single('tour', lambda: A.TourWindow(a))
    pump(root, 0.2)
    assert a.single('tour', lambda: A.TourWindow(a)) is t       # one tour at a time
    for _ in range(len(t.st) + 2):
        t.next()
        pump(root, 0.05)
    assert not t.w.winfo_exists() and a.cfg['tour_done'] is True
    a.cfg['tour_done'] = False
    t2 = a.single('tour', lambda: A.TourWindow(a))
    t2.v_never.set(False)
    t2.close()                                                   # Skip without "don't show again"
    pump(root, 0.1)
    assert a.cfg['tour_done'] is False
    assert not a._errors, a._errors


def test_text_scales_with_window(app):
    import ui_theme
    a, root = app, app.root
    f = ui_theme.F(-16)
    w, h = 1720, 720
    if sys.platform == 'darwin':                     # macOS never lets a window outgrow the screen: start smaller
        w, h = root.winfo_screenwidth() // 2, (root.winfo_screenheight() - 120) // 2
        root.minsize(200, 200)
        a._base_wh = (w, h)
    root.geometry(f'{w}x{h}+0+30'); pump(root, 0.5)
    small = f.actual('size')
    root.geometry(f'{w * 2}x{h * 2 - 40}+0+30'); pump(root, 0.5)
    assert abs(f.actual('size')) > abs(small)
    assert not a._errors, a._errors



def test_log_accuracy_and_never_lose_a_contact(app, monkeypatch):
    import app as A
    a = app
    a.eng.freq = 7031000
    q = a.qso
    q._new_partner('W6XX'); a._refresh_info()                   # band captured at the start
    a.eng.freq = 14030000                                        # user QSYs before pressing LOG
    q.rst_rcvd, q.sent_report, q.they_ended, q.name = '579', True, True, 'BOB'
    a._push_fields(); a._refresh_info()
    assert a.alert and a.alert.code == 'LOG'                     # "contact complete - press LOG"
    assert a.log_qso() is True
    rec = open(a.cfg['log_path']).read().split('<EOR>')[-2]
    assert '<CALL:4>W6XX' in rec and '<BAND:3>40M' in rec and '<FREQ:8>7.031000' in rec and '<RST_RCVD:3>579' in rec
    # same call again within 15 min: asks (answer No) -> not logged twice
    q._new_partner('W6XX'); q.freq = 7031000; q.rst_rcvd = '579'
    a._push_fields()
    n = open(a.cfg['log_path']).read().count('<EOR>')
    assert a.log_qso() is False
    assert open(a.cfg['log_path']).read().count('<EOR>') == n
    # finished contact, partner changes before LOG -> offered, Yes logs it
    asked = []
    monkeypatch.setattr(A.messagebox, 'askyesno', lambda t, m, **k: asked.append(t) or t == 'Log this contact?')
    q._new_partner('K1ABC'); q.freq = 7031000
    q.rst_rcvd, q.sent_report, q.sent_73 = '599', True, True
    a._push_fields(); a._refresh_info()
    q._new_partner('N0XYZ'); a._push_fields(); a._refresh_info()
    assert 'Log this contact?' in asked
    assert '<CALL:5>K1ABC' in open(a.cfg['log_path']).read()
    assert not a._errors, a._errors


def test_spots_sorted_with_marks(app):
    import app as A, time as _t, qso as Q
    a, root = app, app.root

    class FakeRBN:
        connected = True
        def on_band(self, b):
            now = _t.time()
            return [dict(call='K1ABC', hz=7035000, wpm=25, snr=10, t=now, kind='CQ', near=True),
                    dict(call='W6XX', hz=7021000, wpm=20, snr=8, t=now, kind='CQ', near=True),
                    dict(call='N0XYZ', hz=7028000, wpm=22, snr=9, t=now, kind='CQ', near=True)]
    a.eng.rbn = FakeRBN()
    a.eng.freq = 7030000
    Q.append_log(a.cfg['log_path'], '<CALL:4>W6XX <BAND:3>40M <EOR>\n')
    a.visited.add(('N0XYZ', '40M'))
    sw = A.SpotsWindow(a, band='40M')
    pump(root, 0.2)
    rows = [sw.tv.item(i, 'values') for i in sw.tv.get_children()]
    assert [r[1] for r in rows] == ['W6XX', 'N0XYZ', 'K1ABC']           # by frequency
    assert rows[0][3] == 'LOGGED (dupe)' and rows[1][3] == 'been there' and rows[2][3] == ''
    assert not a._errors, a._errors



def test_new_spot_clears_everything(app):
    from alerts import Alert
    a, root = app, app.root
    a.txt.insert('end', 'OLD COPY TEXT'); a.ptxt.insert('end', 'old plain english')
    a.qso._new_partner('W6XX'); a.qso.name = 'BOB'; a._push_fields()
    a.show_alert(Alert(code='QRM', plain='x', action='a', reply='SRI QRM PSE RPT'))
    a.start_spot('k1abc', 7031000)
    pump(root, 0.2)
    assert 'OLD COPY' not in a.txt.get('1.0', 'end') and not a.ptxt.get('1.0', 'end').strip()
    assert a.fields['call'].get() == 'K1ABC' and a.fields['name'].get() == '' and a.qso.freq == 7031000
    assert a.lbl_rxcond.cget('text') == ''
    t = a.tabs.get('contest')
    if t is not None and getattr(t, 'session', None) is not None:
        assert t.session.call == 'K1ABC' and not t.session.rcvd
    assert not a._errors, a._errors


def test_boxes_are_caps_and_qsy_note_clears(app):
    from alerts import license_block_alert
    a, root = app, app.root
    a.fields['name'].set('Bob'); a.fields['qth'].set('San Diego')
    a.v_free.set('tnx fer call')
    assert (a.fields['name'].get(), a.fields['qth'].get(), a.v_free.get()) == ('BOB', 'SAN DIEGO', 'TNX FER CALL')
    a.eng.freq = 7010000
    a.show_alert(license_block_alert('Outside your privileges'))
    pump(root, 0.1)
    assert a.alert and a.alert.code == 'QSY'
    a.eng.freq = 7030000
    a._event('rig', None)
    pump(root, 0.1)
    assert not a.alert                                       # moved -> note gone
    assert not a._errors, a._errors


def test_gridtracker_gets_every_heard_call(app):
    a = app
    sent = []
    a.eng.gt.decode = lambda m, snr=0, tone=700: sent.append(m)
    rows = [(712.0, 'W6XX', 22, 30, 'CQ CQ DE W6XX', 1), (640.0, 'K1ABC', 25, 28, 'KO6EJV DE K1ABC', 2)]
    for _ in range(3):
        a._event('skim', rows)
    assert 'CQ W6XX' in sent and 'KO6EJV K1ABC' in sent
    n = len(sent)
    a._event('skim', rows)
    assert len(sent) == n                                    # not repeated within a minute
    a.start_spot('N0XYZ', 7031000)
    assert any('N0XYZ' in m for m in sent)
    assert not a._errors, a._errors


def test_band_and_spot_set_the_radio_mode(app):
    import rigcontrol as RC
    a = app

    class FakeRig(RC.NoRig):
        def __init__(self):
            self.calls = []
        def set_cw_mode(self):
            self.calls.append('CW'); return True
        def set_data_mode(self):
            self.calls.append('PKTUSB'); return True
        def set_freq(self, hz):
            self.calls.append(int(hz)); return True
    r = a.eng.rig = FakeRig()
    a.eng.mode = 'USB'
    hz, ok = a.eng.qsy_band('40M')
    assert r.calls[0] == 'CW' and r.calls[1] == hz          # mode first, then frequency
    r.calls.clear()
    a.eng.qsy_freq(7031000)                                  # already CW now: no second mode change
    assert r.calls == [7031000]
    a.eng.cfg['key_method'] = 'audio'; a.eng.cfg['tone'] = 700
    r.calls.clear()
    assert a.eng.qsy_freq(7031000) == 7030300                # USB dial below the CW signal
    assert r.calls == ['PKTUSB', 7030300]


def test_manual_tuning_for_remote_ops(app):
    import app as A
    import rigcontrol as RC
    a, root = app, app.root
    assert A.parse_freq('7030') == 7030000 and A.parse_freq('7.0305') == 7030500
    assert A.parse_freq('14 025.5') == 14025500 and A.parse_freq('7030500') == 7030500 and A.parse_freq('abc') == 0

    class FakeRig(RC.NoRig):
        def __init__(self):
            self.f = [7030000]
        def get_freq(self):
            return self.f[-1]
        def set_freq(self, hz):
            self.f.append(int(hz)); return True
    r = a.eng.rig = FakeRig()
    a.eng.freq = 7030000
    for _ in range(3):
        a.tune_by(100)                                   # three quick clicks -> one CAT command
    pump(root, 0.6)
    assert r.f == [7030000, 7030300] and a.eng.freq == 7030300
    a.tune_by(-1000); pump(root, 0.6)
    assert r.f[-1] == 7029300
    w = a._freq_entry()                                  # click the frequency, type, Enter
    w.var.set('7.040'); w.go(); pump(root, 0.6)
    assert r.f[-1] == 7040000
    assert not a._errors, a._errors



def test_hear_radio_on_pc_with_mute(app):
    a, root = app, app.root
    started = []
    L = a.eng.listen
    L.start = lambda dev, fs, forbid=None: (started.append(dev), setattr(L, 'stream', object()),
                                            setattr(L, 'device_name', 'Speakers'))[-1] or (True, 'ok')
    assert a.btn_mute.cget('text') == 'MUTED' and not L.on            # off by default
    assert a.toggle_mute() and L.on and a.btn_mute.cget('text') == 'ON' and started
    a._listen_quiet = False                                              # start-up guard over
    a.sc_af.set(30); pump(root, 0.1)
    assert abs(L.volume - 0.3) < 0.02 and a.cfg['listen_vol'] == 30
    a.toggle_mute()
    assert not L.on and a.btn_mute.cget('text') == 'MUTED'
    assert not a._errors, a._errors


def test_clear_spot_to_call_cq(app):
    import qso as Q
    busy = [7026000, 7028500, 7031000, 7033000, 7040000]
    picks = Q.open_freqs('40M', 'General', busy)
    assert picks
    for f, gap in picks:
        assert 7025000 <= f <= 7060000 and Q.cw_allowed(f, 'General')[0]
        assert min(abs(f - b) for b in busy + [7030000, 7055000]) >= 1500
    assert all(f >= 7025000 for f, _ in Q.open_freqs('40M', 'Technician', busy))
    a = app
    a.eng.freq = 7030000
    hz = a.find_open_freq()
    assert hz and a.v_sug.get() == 'QRL?'
    assert not a._errors, a._errors


def test_power_box_sets_radio_watts(app):
    import rigcontrol as RC
    a, root = app, app.root

    class FakeRig(RC.NoRig):
        def __init__(self):
            self.p = []
        def get_freq(self):
            return 7030000
        def get_power(self):
            return 0.5
        def set_power(self, frac):
            self.p.append(round(frac, 3)); return True
    a.cfg['max_power_w'] = 100
    r = a.eng.rig = FakeRig()
    pump(root, 2.5)                                    # rig loop reads the power once
    assert a.v_pwr.get() == 50 and str(a.sp_pwr.cget('state')) == 'normal'
    a.v_pwr.set(25); a._power_changed(); pump(root, 0.8)
    assert r.p[-1] == 0.25 and a.eng.power_w == 25
    a.v_pwr.set(500); a._power_changed(); pump(root, 0.8)
    assert r.p[-1] == 1.0 and a.v_pwr.get() == 100     # capped at the radio's maximum
    assert not a._errors, a._errors


def test_chat_waits_for_enter_by_default(app):
    a = app
    t = a.tabs.get('chat')
    if t is None:
        return
    sent = []
    a.eng.stream_word = lambda w: sent.append(w)
    t.v_in.set('CQ CQ ')
    t._typed(user=True)
    assert sent == [] and not t.v_live.get()
    assert not a._errors, a._errors


def test_fixed_speed_wins_when_you_pick_it(app):
    a = app
    a.v_match.set(True); a._save_quick()
    a.eng._their_wpm = 30
    assert a.eng.tx_wpm() == 30
    a.v_manual.set(18); a._manual_wpm_set()                  # arrow click on the fixed box
    assert not a.v_match.get() and a.eng.tx_wpm() == 18
    a.v_match.set(True); a._match_toggled()
    assert a.eng.tx_wpm() == 30
    a._manual_wpm_set(typed=True)                            # focus/typing with no change keeps matching
    assert a.v_match.get()
    assert not a._errors, a._errors


def test_spots_header_sort_and_search(app):
    import app as A, time as _t
    assert A.call_matches('W6XX', 'W6') and not A.call_matches('KW6X', 'W6')
    assert A.call_matches('KO6EJV', '6') and A.call_matches('W1AW/6', '6') and not A.call_matches('W1AW', '6')
    assert A.call_matches('K1ABC', 'K*C') and A.call_matches('N0XYZ', '*Z') and A.call_matches('X', '')
    a = app

    class FakeRBN:
        connected = True
        def on_band(self, b):
            now = _t.time()
            return [dict(call='K1ABC', hz=7035000, wpm=25, snr=10, t=now - 60, kind='CQ', near=True),
                    dict(call='W6XX', hz=7021000, wpm=20, snr=18, t=now, kind='CQ', near=True),
                    dict(call='KO6EJV', hz=7028000, wpm=32, snr=5, t=now - 300, kind='CQ', near=True)]
    a.eng.rbn = FakeRBN()
    sw = A.SpotsWindow(a, band='40M')
    calls = lambda: [sw.tv.item(i, 'values')[1] for i in sw.tv.get_children()]
    assert calls() == ['W6XX', 'KO6EJV', 'K1ABC']                       # by kHz
    sw.sort_by('wpm'); assert calls() == ['KO6EJV', 'K1ABC', 'W6XX']    # fastest first
    sw.sort_by('wpm'); assert calls() == ['W6XX', 'K1ABC', 'KO6EJV']    # click again: reversed
    sw.sort_by('call'); assert calls() == ['K1ABC', 'KO6EJV', 'W6XX']
    sw.sort_by('age'); assert calls()[0] == 'W6XX'                       # newest first
    sw.v_find.set('6'); sw.refresh(rearm=False)
    assert sorted(calls()) == ['KO6EJV', 'W6XX'] and '2 of 3' in sw.lbl.cget('text')
    sw.v_find.set('K'); sw.refresh(rearm=False)
    assert sorted(calls()) == ['K1ABC', 'KO6EJV']
    assert not a._errors, a._errors


def test_band_conditions_day_night_and_errors(app):
    a = app
    a._show_cond({'bands': {'80m-40m': ('Good', 'Poor')}, 'sfi': '120', 'k': '2', 'noise': 'S1', 'updated': 'x'})
    d, n = a._cond_dots['80m-40m']
    assert d.cget('fg') == a.COND_COL['good'] and n.cget('fg') == a.COND_COL['poor']
    assert a._cond_dot_tips['80m-40m'][0].text == '80m-40m by DAY: Good'
    a._show_cond({'error': 'timed out'})
    assert a._cond_head.cget('text') == 'BANDS ?' and 'timed out' in a._cond_tip.text
    assert not a._errors, a._errors


def test_them_box_shows_country(app):
    import app as A
    a = app
    a.qso._new_partner('JA1XYZ'); a._push_fields(); a._refresh_info()
    assert a.lbl_country.cget('text').startswith('Japan')
    assert A.call_matches('JA1XYZ', 'JAPAN') and not A.call_matches('W6XX', 'JAPAN')
    assert not a._errors, a._errors


def test_chat_clear_and_new_room_on_band_change(app):
    a = app
    t = a.tabs.get('chat')
    if t is None:
        return
    t.bubble('KJ6BXN', 'HW CPY? K')
    t.room.heard('KJ6BXN'); t._upsert('KJ6BXN'); t.room.partner = 'KJ6BXN'
    assert 'HW CPY' in t.txt.get('1.0', 'end') and t.tree.get_children()
    t.clear()
    assert 'HW CPY' not in t.txt.get('1.0', 'end') and not t.tree.get_children() and not t.room.partner
    t.bubble('W6XX', 'CQ CQ K')
    a.eng.rig_ok = True
    a.eng.freq = 7030000; a._event('rig', None)
    a.eng.freq = 14030000; a._event('rig', None)              # 40 m -> 20 m: fresh room
    assert 'CQ CQ' not in t.txt.get('1.0', 'end') and 'Band changed to 20M' in t.txt.get('1.0', 'end')
    a.eng.freq = 14031000; a._event('rig', None)              # tuning within the band keeps it
    assert 'Band changed' in t.txt.get('1.0', 'end')
    assert not a._errors, a._errors


def test_colour_theme_switches_live_and_back(app):
    import app as A
    import morse_strip
    import ui_theme as T
    a = app
    amber = dict(T.THEMES['AMBER'])
    assert T.THEME == 'AMBER'
    w = A.SetupWizard(a)
    a.root.update()
    try:
        assert T.set_theme('CYAN', a.root)
        g = T.THEMES['CYAN']
        assert A.FG == g['FG'] and A.ACC == g['ACC'] and A.LOW == g['LOW']      # later windows match
        assert a.txt.cget('fg').lower() == g['RX']                               # open widgets repainted
        assert morse_strip.MorseStrip.RXC.fget(None) == g['ACC']
        assert str(a.lbl_freq.cget('fg')).lower() in {v.lower() for v in g.values()}
        a.single('settings', lambda: A.SettingsDialog(a))
        a.root.update()
        assert T.set_theme('AMBER', a.root)
        assert A.FG == amber['FG'] and a.txt.cget('fg').lower() == amber['RX']
    finally:
        T.set_theme('AMBER', a.root)
        w.close()
        for t in a.root.winfo_children():
            if isinstance(t, A.tk.Toplevel):
                t.destroy()
    assert not a._errors, a._errors


def test_every_theme_has_distinct_roles():
    import ui_theme as T
    for n, p in T.THEMES.items():
        assert set(p) == set(T.ROLES), n
        vals = [v.lower() for k, v in p.items() if k != 'RX']
        assert len(set(vals)) == len(vals), n
        assert p['RX'] == p['FG'] and p['BG'] == '#000000', n


def test_mic_mode_offered_once_and_never_while_setting_up_a_radio(app, monkeypatch):
    import app as A
    a = app
    asked = []
    monkeypatch.setattr(A.messagebox, 'askyesno', lambda *x, **k: asked.append(1) or False)
    monkeypatch.setattr(A, 'dev_labels', lambda kind: ['Microphone (Realtek) [MME]'])
    monkeypatch.setattr(a, '_busy_modal', lambda: False)
    keep = {k: a.cfg.get(k) for k in ('mic_offered', 'cat_backend', 'setup_done', 'expert_mode', 'mic_mode')}
    try:
        a.cfg.update(mic_offered=False, cat_backend='hamlib_launch', setup_done=True, expert_mode=False)
        a._offer_mic_mode()
        assert not asked                                   # mid-way through setting up a radio: quiet
        a.cfg['cat_backend'] = 'none'
        a._offer_mic_mode(); a._offer_mic_mode()
        assert asked == [1] and a.cfg['mic_offered']        # once, ever
        a.cfg['mic_offered'] = False
        monkeypatch.setattr(A, 'dev_labels', lambda kind: ['FTXMic (USB Audio Device) [MME]'])
        a._offer_mic_mode()
        assert asked == [1]                                # radio sound card plugged in: quiet
    finally:
        a.cfg.update(keep)
    assert not a._errors, a._errors


def test_expert_mode_splits_my_sidetone_from_theirs(app):
    a = app
    keep = a.cfg.get('expert_mode'), a.cfg.get('call')
    try:
        a.cfg.update(expert_mode=True, call='KO6EJV')
        a.qso.reset()
        a._rx_text('KO6EJV DE W6XX UR RST 569 NAME RICHARD K ')
        assert a.qso.rst_rcvd == '569' and not a.qso.sent_report
        a._rx_text('W6XX DE KO6EJV UR RST 599 NAME DERIC BK ')
        assert a.qso.rst_rcvd == '569'                     # my own 599 is not their report
        assert a.qso.sent_report
        assert 'NAME DERIC' in a.txt.get(*a.txt.tag_ranges('tx')[-2:])
    finally:
        a.cfg['expert_mode'], a.cfg['call'] = keep
        a._selfsplit = None
    assert not a._errors, a._errors


def test_dpad_picks_stations_and_battery_saver(app, monkeypatch):
    import field
    a = app
    a._field_start()
    rows = [(712.0, 'W6XX', 22, 12, 'CQ DE W6XX', 2), (640.0, 'K1ABC', 25, 9, 'x', 3)]
    for _ in range(3):
        a.skim_rows = a._stable_calls(rows)
    a._draw_callers()
    a._dpad_station(1)
    first = a.qso.call
    a._dpad_station(1)
    assert first and a.qso.call and a.qso.call != first
    # arrows are left alone while typing in a box
    class E:
        widget = a.ent_sug
    assert not a._dpad_ok(E()) and a._dpad_ok(E(), updown=True)
    started = []
    monkeypatch.setattr(a, 'start_audio', lambda: started.append(1))
    monkeypatch.setattr(field, 'battery', lambda: (22, False))
    a.cfg['low_power'] = 'auto'
    a._apply_power()
    assert a.eng.low_power and started and 'LOW POWER' in a.lbl_bat.cget('text')
    monkeypatch.setattr(field, 'battery', lambda: (22, True))         # plugged in
    a._apply_power()
    assert not a.eng.low_power and 'LOW POWER' not in a.lbl_bat.cget('text')
    a._gps_fix(32.77, -117.02, 'test')
    assert a.cfg['grid'] == 'DM12LS'
    assert not a._errors, a._errors


def test_sdr_is_the_dial_without_cat(app, monkeypatch):
    a = app
    class FakeSdr:
        err = ''
        freq = 7030000
        def tune(self, hz):
            self.freq = hz
        def stop(self):
            pass
    a.eng.sdr = FakeSdr()
    try:
        assert a.eng.tune_dial(7040000) == 7040000 and a.eng.sdr.freq == 7040000 and a.eng.freq == 7040000
    finally:
        a.eng.sdr = None
    assert not a._errors, a._errors


def test_mic_profile_sets_expert_and_leaving_clears_it(app):
    import app as A
    c = {}
    A.apply_profile(c, 'mic')
    assert c['expert_mode'] and c['mic_mode'] and c['cat_backend'] == 'none'
    A.apply_profile(c, 'usbrig')
    assert not c['expert_mode'] and not c['mic_mode']


def test_wizard_rtl_sdr_receive_only(app, monkeypatch):
    import app as A
    import field
    monkeypatch.setattr(field, 'rtl_available', lambda: True)
    a = app
    w = A.SetupWizard(a)
    a.root.update()
    try:
        w.step = 1
        w.show()
        w.v_radio.set('RTL-SDR (receive only)')
        w.v_prof.set('sdr')
        assert w.check1() is None
        assert w.c['profile'] == 'sdr' and w.c['rx_source'] == 'sdr' and w.c['expert_mode']
        w.step = 2
        w.show()
        a.root.update()
        w.v['sdr_mhz'].set('14.050')
        w.v['sdr_gain'].set('35')
        w._sync()
        assert w.check2() is None
        assert w.c['sdr_freq'] == 14_050_000 and w.c['sdr_gain'] == '35' and 'sdr_mhz' not in w.c
        w.v['sdr_mhz'].set('abc')
        w._sync()
        assert w.check2()                                   # bad frequency is refused
        A.apply_profile(w.c, 'usbrig')                      # picking a real radio again: audio comes back
        assert w.c['rx_source'] == 'audio' and not w.c['expert_mode']
    finally:
        w.close()
    assert not a._errors, a._errors


def test_wizard_trusdx_with_digirig_lite(app, monkeypatch):
    import app as A
    import cm108
    import rigcontrol
    monkeypatch.setattr(rigcontrol, 'find_trusdx_port', lambda: '/dev/ttyUSB0')
    a = app
    w = A.SetupWizard(a)

    def words():
        return ' '.join(str(c.cget('text')) for c in w.body.winfo_children() if 'text' in c.keys())
    try:
        w.step = 1
        w.show()
        w.v_radio.set('(tr)uSDX + Digirig Lite')
        w.v_prof.set('digirig_hf')
        assert w.check1() is None
        w.step = 2
        for state, says in (('ok', 'PTT ready'), ('denied', 'allow_ptt.sh'), ('missing', 'not found')):
            monkeypatch.setattr(cm108, 'status', lambda: (state, ''))
            w.show()
            a.root.update()
            assert says in words()
        w.c['audio_in'] = w.c['audio_out'] = 'USB PnP Sound Device'
        assert w.check2() is None and w.c['cat_backend'] == 'hamlib_launch'
        w.v['cat_port'].set('')                             # radio's USB-C not connected: still able to send
        w._sync()
        w.c['audio_in'] = w.c['audio_out'] = 'USB PnP Sound Device'
        assert w.check2() is None and w.c['cat_backend'] == 'none'
        A.apply_profile(w.c, 'usbrig')                      # another radio: nothing of the Lite stays behind
        assert w.c['ptt_method'] == 'VOX' and w.c['audio_out_ch'] == 'Both' and w.c['cat_dtr'] == 'Default'
    finally:
        w.close()
    assert not a._errors, a._errors


def test_mac_button_acts_like_a_button(app):
    import ui_theme
    hits = []
    b = ui_theme.MacButton(app.root, text='GO', command=lambda: hits.append(1), bg='#000000', fg='#ffb000',
                           activebackground='#ff8c00', relief='flat')
    b.pack()
    app.root.update()
    b.event_generate('<Enter>')
    assert str(b.cget('state')) == 'active'
    b.event_generate('<ButtonRelease-1>', x=2, y=2)
    b.event_generate('<Leave>')
    assert hits == [1] and str(b.cget('state')) == 'normal'
    b.event_generate('<ButtonRelease-1>', x=-50, y=2)          # let go outside: no click
    b.config(state='disabled')
    b.invoke()
    assert hits == [1]
    b.config(command=lambda: hits.append(2), state='normal')
    b.invoke()
    assert hits == [1, 2]


def test_mac_menubutton_drops_its_menu(app, monkeypatch):
    import ui_theme
    b = ui_theme.MacMenubutton(app.root, text='WHERE?', bg='#000000', fg='#ffb000')
    m = tk.Menu(b, tearoff=0)
    b['menu'] = m
    got = []
    monkeypatch.setattr(m, 'tk_popup', lambda x, y: got.append((x, y)))
    b.invoke()
    assert len(got) == 1


def test_contest_tab_opens_without_a_name(app):
    app.cfg['name'] = ''
    app.nb.select(2)
    pump(app.root, 0.3)
    assert 'contest' in app.tabs
    assert not app._errors, app._errors


@pytest.mark.skipif(sys.platform != 'darwin', reason='Mac only')
def test_mac_bundled_font_loads():
    import subprocess                                          # like main.py: fonts first, then the first window
    code = ("import sys, tkinter as tk, tkinter.font as tf; sys.path.insert(0, sys.argv[1]); sys.argv[0] = "
            "sys.argv[1] + '/main.py'; import macos, ui_theme; print(macos.load_font(sys.argv[1] + "
            "'/fonts/Px437_IBM_VGA_8x16.ttf')); ui_theme.load_fonts(); r = tk.Tk(); "
            "print(ui_theme.UI in tf.families(r), tf.Font(family=ui_theme.UI, size=-16).actual())")
    out = subprocess.run([sys.executable, '-c', code, ROOT], capture_output=True, text=True, timeout=60)
    assert out.stdout.startswith('True\nTrue'), out.stdout + out.stderr
