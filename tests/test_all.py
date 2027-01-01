"""Unit tests for the engine (no audio hardware, no radio, no GUI).  Run:  python -m pytest tests"""
import difflib
import os
import sys
import threading

import numpy as np
import pytest

sys.path[:0] = [os.path.dirname(os.path.dirname(os.path.abspath(__file__))), os.path.dirname(os.path.abspath(__file__))]

from synth import keying, audio                     # noqa: E402
from decoder import CWDecoder                        # noqa: E402
import qso as Q                                      # noqa: E402
import plain as PL                                   # noqa: E402
from endings import Ender                            # noqa: E402
from contest import ContestSession, parse_exchange   # noqa: E402
from practice import FistGrader                      # noqa: E402
from recorder import Recorder                        # noqa: E402
from qcodes import define                            # noqa: E402
from chat import ChatRoom                            # noqa: E402
import online as ON                                  # noqa: E402

TEXT = "CQ CQ DE W1AW W1AW K TNX FER CALL UR RST 599 NAME BOB QTH NEWINGTON CT HW? <KN>"


def decode(seq, snr=15, tone=700):
    x = audio(seq, tone=tone, snr_db=snr)
    d = CWDecoder(tone=650)
    out = []
    for i in range(0, len(x), 1024):
        out += d.process(x[i:i + 1024])
    out += d.flush()
    return ' '.join(''.join(out).split()), d


@pytest.mark.parametrize('wpm', [8, 13, 18, 25, 32, 40])
def test_decoder_accuracy_and_speed(wpm):
    s, d = decode(keying(TEXT, wpm, jitter=0.05), snr=12)
    assert difflib.SequenceMatcher(None, s, TEXT).ratio() > 0.97
    assert abs(d.wpm - wpm) / wpm < 0.08


def test_decoder_speed_change():
    s, d = decode(keying(TEXT, 15) + keying(TEXT, 30))
    assert abs(d.wpm - 30) < 2
    assert s.count('NEWINGTON') == 2


def test_decoder_farnsworth():
    s, _ = decode(keying(TEXT, 25, farns=12))
    assert 'NEWINGTON' in s and 'W1AW' in s


def test_qso_flow():
    cfg = dict(call='KO6EJV', name='DERIC', qth='LA MESA CA', grid='DM12LS')
    q = Q.QSO('KO6EJV')
    q.feed('CQ CQ CQ DE W1AW W1AW K ')
    assert q.state == 'cq_heard' and q.call == 'W1AW'
    q.note_sent(q.suggest(cfg, '579'))
    q.feed('KO6EJV DE W1AW GE UR RST 5NN NAME BOB QTH NEWINGTON CT GRID FN31 HW? KN ')
    assert (q.rst_rcvd, q.name, q.qth, q.grid) == ('599', 'BOB', 'NEWINGTON CT', 'FN31')
    assert 'UR RST 579' in q.suggest(cfg, '579')


def test_license_guard():
    assert Q.cw_allowed(7040000, 'Technician')[0]
    assert not Q.cw_allowed(14050000, 'Technician')[0]
    assert Q.cw_allowed(14050000, 'General')[0]
    assert Q.cw_allowed(146520000, 'Technician')[0]


def test_is_call():
    for w in ('W1AW', 'KO6EJV', '2E0ABC', 'VE3/W1AW', 'W1AW/P'):
        assert PL.is_call(w), w
    for w in ('100W', '72F', '5NN', 'FN31', 'IC7300'):
        assert not PL.is_call(w), w


def test_plain_english():
    t = PL.translate('KO6EJV DE W1AW TNX FER CALL UR RST 579 579 HW? <KN>', 'KO6EJV')
    assert 'thanks for the call' in t and 'moderately strong' in t and 'over to you only' in t
    assert t.count('579') == 1


def test_endings_and_id():
    e = Ender('KO6EJV')
    assert e.finish('CQ')[0] == 'CQ CQ CQ DE KO6EJV KO6EJV K'
    assert e.finish('CQ POTA')[1] == 'K'
    full, code = e.finish('GE BOB UR RST 579 NAME DERIC', 'W1AW')
    assert code == 'KN' and full.endswith('W1AW DE KO6EJV <KN>')
    e.note_sent(full)
    assert e.finish('AGN?', 'W1AW') == ('AGN? BK', 'BK')
    assert e.finish('TNX FER QSO 73', 'W1AW')[1] == 'SK'
    assert e.finish('KEEP GOING', 'W1AW', keep_over=True) == ('KEEP GOING', 'NONE')


def test_qcodes():
    assert define('QRM?')[0] == 'Q-CODE'
    assert define('AGN')[0] == 'ABBR'
    assert define('ZZZ') is None


def test_contest_sst_run(tmp_path):
    s = ContestSession('SST', 'KO6EJV', {'name': 'DERIC', 'state': 'CA'}, str(tmp_path))
    assert s.next_action()[0] == 'CQ'
    s.feed('W1AW W1AW ')
    assert s.next_action() == ('SEND EXCHANGE', 'W1AW DERIC CA', False)
    s.sent('SEND EXCHANGE')
    s.feed('TU DERIC BOB CT ')
    assert s.rcvd == {'name': 'BOB', 'spc': 'CT'}
    assert s.next_action() == ('TU + LOG', 'TU BOB KO6EJV', True)
    s.log(7040000)
    s.freq = 7040000
    s.feed('W1AW ')
    assert s.is_dupe(7040000)
    assert 'QSO:  7040 CW' in s.cabrillo()


def test_contest_parsers():
    assert parse_exchange('FD', 'KO6EJV 3A ORG', 'KO6EJV') == {'cls': '3A', 'sec': 'ORG'}
    assert parse_exchange('POTA', 'KO6EJV TU 5NN OR K-1234', 'KO6EJV') == {'rst': '599', 'spc': 'OR',
                                                                           'park': 'K-1234'}


def test_fist_grader_separates_good_and_bad():
    def grade(j, dah_scale=1.0):
        g = FistGrader()
        d = CWDecoder(on_element=g.element, ride_dips=False)   # fist grading: true mark lengths
        seq = [(on, ms * (dah_scale if on and ms > 100 else 1)) for on, ms in keying('PARIS PARIS PARIS', 15, jitter=j)]
        x = audio(seq, snr_db=25)
        for i in range(0, len(x), 1024):
            d.process(x[i:i + 1024])
        return g.grade()
    good, _, _ = grade(0.03)
    sloppy, _, _ = grade(0.25)
    short, tips, _ = grade(0.03, 0.73)
    assert good > sloppy and good >= 85
    assert any('short' in t for t in tips)


def test_chat_room_facts(tmp_path):
    r = ChatRoom('KO6EJV', str(tmp_path))
    for c in 'KO6EJV DE W1AW NAME HR BOB RIG HR IC7300 PWR 100W HW? KO6EJV DE W1AW KN ':
        r.feed(c)
    assert r.buddies['W1AW'].facts['rig'] == 'IC7300'
    assert '100W' not in r.buddies


def test_recorder(tmp_path):
    r = Recorder(2, 8000)
    r.feed(np.ones(20000, dtype=np.float32) * .1)
    path, secs = r.save(str(tmp_path), 'T')
    assert secs == 2.0 and os.path.exists(path)


def test_online_parsers():
    assert ON.parse_lotw_adif('<EOH><CALL:4>W1AW <BAND:3>40M <eor>') == {('W1AW', '40M')}
    assert ON.tqsl_command('tqsl', 'x.adi', 'Home')[-1] == '-x'


def test_pileup_three_stations():
    from skimmer import Skimmer

    def sig(text, wpm, tone, snr, delay, seed):
        rng = np.random.default_rng(seed)
        x = audio(keying(text, wpm, jitter=0.04, rng=rng), tone=tone, snr_db=200, rng=rng)
        return np.concatenate([np.zeros(int(48000 * delay)), x]) * 10 ** ((snr - 20) / 20)
    st = [('W1AW W1AW W1AW TEST', 22, 600, 14, 0.0), ('K6XYZ K6XYZ K6XYZ TEST', 28, 700, 10, 0.4),
          ('N7ABC N7ABC N7ABC TEST', 18, 830, 8, 0.9)]
    parts = [sig(t, w, f, s, d, i) for i, (t, w, f, s, d) in enumerate(st)]
    mix = np.zeros(max(len(p) for p in parts) + 48000)
    for p in parts:
        mix[:len(p)] += p
    mix += np.random.default_rng(9).normal(0, 1, len(mix)) * 0.0707 * np.sqrt(48)
    sk = Skimmer()
    mix = mix.astype(np.float32)
    for i in range(0, len(mix), 1024):
        sk.process(mix[i:i + 1024])
    got = {r[1]: r for r in sk.summary()}
    for call, wpm in (('W1AW', 22), ('K6XYZ', 28), ('N7ABC', 18)):
        assert call in got, got.keys()
        assert abs(got[call][2] - wpm) <= 3


def test_weak_signal_6db():
    s, _ = decode(keying(TEXT, 20, jitter=0.05), snr=6)
    assert difflib.SequenceMatcher(None, s, TEXT).ratio() > 0.97


def test_simulator_operators():
    import random
    from simulator import Simulator
    random.seed(1)
    cfg = dict(call='KO6EJV', name='DERIC', tone=700)
    s = Simulator(cfg, 'answer')
    p = s.partner
    s._respond(f'{p.call} DE KO6EJV KO6EJV K')
    assert p.stage == 'report' and 'UR RST' in p.last_said
    said = p.last_said
    s._respond('AGN?')
    assert p.last_said == said
    s._respond(f'R UR RST 579 NAME DERIC HW? {p.call} DE KO6EJV KN')
    assert p.stage == 'chat'
    s._respond(f'73 {p.call} DE KO6EJV <SK>')
    assert p.stage == 'done' and '<SK>' in p.last_said
    s = Simulator(cfg, 'pileup', callers=3)
    s._respond('CQ CQ DE KO6EJV K')
    assert len(s.stations) == 3 and all(x.stage == 'calling' for x in s.stations)
    pick = s.stations[1].call
    s._respond(f'{pick} 5NN')
    assert s.partner.call == pick and len(s.stations) == 1
    s = Simulator(cfg, 'sst')
    s._respond('CQ SST KO6EJV')
    c = s.stations[0].call
    s._respond(f'{c} DERIC CA')
    assert s.stations[0].last_said.startswith('TU DERIC')


def _guard(**kw):
    import types
    import engine
    cfg = dict(call='KO6EJV', license_guard=True, license_class='General', cat_backend='hamlib_launch',
               key_method='serial', tone=700)
    cfg.update(kw.pop('cfg', {}))
    e = types.SimpleNamespace(cfg=cfg, sim=None, rig_ok=True, freq=7030000, mode='CW', emit=lambda *a: None,
                              earcons=types.SimpleNamespace(play=lambda *a, **k: None))
    for k, v in kw.items():
        setattr(e, k, v)
    return engine.Engine.check_tx(e)[0]


def test_tx_guard_edges():
    assert _guard()
    assert not _guard(rig_ok=False)                                    # CAT down: can't check -> no TX
    assert _guard(rig_ok=False, cfg={'cat_backend': 'none'})           # no CAT at all: operator's call
    assert _guard(rig_ok=False, cfg={'license_guard': False})
    assert not _guard(cfg={'call': ''})
    assert not _guard(freq=7019800)
    # tone keying in USB transmits at dial + tone
    assert not _guard(freq=7124000, mode='PKTUSB', cfg={'key_method': 'audio'})
    assert _guard(freq=7025000, mode='USB', cfg={'key_method': 'audio'})


def test_updater_version_compare():
    import updater as U
    assert U.newer('3.4.10', '3.4.9') and not U.newer('3.4.0', '3.4.0') and not U.newer('v3.3.1', '3.4.0')


def test_bandcond_parse():
    import bandcond
    x = ('<solarflux>87</solarflux><kindex> 1</kindex><band name="80m-40m" time="day">Fair</band>'
         '<band name="80m-40m" time="night">Good</band>')
    r = bandcond.parse(x)
    assert r['bands']['80m-40m'] == ('Fair', 'Good') and r['sfi'] == '87' and r['k'] == '1'


def test_deepcw_measures_their_speed():
    deepcw = pytest.importorskip('deepcw')
    if not deepcw.available():
        pytest.skip('onnxruntime not installed')
    from rig import tone_waveform
    rng = np.random.default_rng(1)
    for wpm in (5, 15, 25, 35):
        s = tone_waveform('CQ CQ DE W1AW W1AW K KO6EJV DE W1AW GM UR RST 579 NAME JOHN QTH CT HW? KN THE FLOOR',
                          wpm, 48000, 700, amp=1.0)
        x = np.concatenate([np.zeros(48000), s, np.zeros(96000)])
        x = (0.1 * x + 0.1 * rng.normal(0, 1.0, len(x))).astype(np.float32)
        d = deepcw.DeepCW(48000)
        for i in range(0, len(x), 1024):
            d.process(x[i:i + 1024], tone=700)
        txt = d.transcript
        assert d.wpm is not None and abs(d.wpm - wpm) < 0.08 * wpm, (wpm, d.wpm)
        assert 'NAME JOHN QTH CT' in txt, (wpm, txt)                 # words spaced right, slow too


def test_rbn_spots_and_region():
    import rbn
    assert rbn.region_of('KO6EJV') == 'NA' and rbn.region_of('VE6WZ') == 'NA' and rbn.region_of('F4GOU') == 'DX'
    r = rbn.RBN('KO6EJV')
    lines = ['DX de K5TR-1-#: 10115.20  N5EEI          CW    10 dB  22 WPM  CQ      2001Z',
             'DX de F4GOU-#:   3564.00  IZ1CQD         CW    23 dB  21 WPM  CQ      2001Z',
             'DX de W3OA-#:    7007.90  HA8RC          CW     4 dB  22 WPM  CQ      2001Z',
             'DX de KM3T-2-#: 14080.0   K1ABC          RTTY  20 dB  45 BPS  CQ      2001Z',
             'junk']
    assert [r.feed(x) for x in lines] == [True, True, True, False, False]
    assert r.counts() == {'30M': 1, '40M': 1} and r.counts(near_only=False)['80M'] == 1
    assert r.on_band('40M')[0]['call'] == 'HA8RC' and r.counts(now=1e12) == {}


def test_install_options_are_defaults(tmp_path, monkeypatch):
    import json
    import config
    (tmp_path / 'install_options.json').write_text(json.dumps({'update_check': False, 'rbn_enable': False,
                                                               'bandcond_enable': True, 'call': 'HACK'}))
    monkeypatch.setattr(sys, 'argv', [str(tmp_path / 'main.py')])
    monkeypatch.setattr(config, 'CFG_PATH', str(tmp_path / 'config.json'))
    c = config.load_cfg()
    assert c['update_check'] is False and c['rbn_enable'] is False and c['call'] == ''   # only network keys
    (tmp_path / 'config.json').write_text(json.dumps({'update_check': True}))
    assert config.load_cfg()['update_check'] is True                                     # Rig Setup wins


def test_trusdx_preset():
    import radios
    from config import DEFAULTS
    cfg = dict(DEFAULTS)

    def apply_profile(c, key):
        c['profile'] = key
    r = radios.apply_radio(cfg, '(tr)uSDX (DL2MAN)', apply_profile)
    assert r and cfg['rig_model'] == 2028 and cfg['cat_baud'] == 38400      # TS-480 driver: 2055 stalls on '?;'
    assert cfg['key_method'] == 'audio' and cfg['ptt_method'] == 'CAT' and cfg['hamlib_ptt'] == 'RIG'
    assert cfg['cat_rts'] == 'Off' and cfg['cat_dtr'] == 'Off' and cfg['profile'] == 'digirig_hf'
    assert cfg['cat_quirks'] == 'trusdx'


def test_trusdx_digirig_lite_preset(monkeypatch):
    import radios
    import rigcontrol
    from config import DEFAULTS
    for port, backend in (('/dev/ttyUSB0', 'hamlib_launch'), ('', 'none')):      # with / without the radio's USB-C
        monkeypatch.setattr(rigcontrol, 'find_trusdx_port', lambda: port)
        cfg = dict(DEFAULTS, cat_port='COM_OLD')
        assert radios.apply_radio(cfg, '(tr)uSDX + Digirig Lite', lambda c, k: c.__setitem__('profile', k))
        assert cfg['ptt_method'] == 'CM108' and cfg['key_method'] == 'audio' and cfg['audio_out_ch'] == 'Left'
        assert cfg['cat_port'] == port and cfg['cat_backend'] == backend
    cmd = rigcontrol.make_rig(dict(cfg, cat_backend='hamlib_launch', cat_port='/dev/ttyUSB0')).command_line()
    assert cmd[cmd.index('-m') + 1] == '2028' and '-P' not in cmd           # the app keys the Lite, not Hamlib
    assert 'dtr_state=OFF' in cmd[-1] and 'rts_state=OFF' in cmd[-1]
    radios.apply_radio(cfg, 'Icom IC-7300', lambda c, k: None)
    assert cfg['cat_quirks'] == ''                                        # quirks don't leak to the next radio


def test_trusdx_quirks_skip_level_cat():
    import rigcontrol
    sent = []
    rig = rigcontrol.HamlibRig(quirks='trusdx')
    rig.cmd = lambda line: (sent.append(line) or ({}, 0))
    assert rig.get_power() is None and rig.get_af() is None
    assert rig.set_power(0.5) is False and rig.set_af(0.5) is False and rig.set_wpm(20) is False
    assert rig.set_data_mode() and sent == ['M USB 0']                    # no PKTUSB on a truSDX
    plain = rigcontrol.HamlibRig()
    plain.cmd = lambda line: (sent.append(line) or ({}, 0))
    plain.set_data_mode()
    assert sent[-1] == 'M PKTUSB 0'


def test_find_cm108(tmp_path, monkeypatch):
    import cm108
    if not cm108.LINUX:
        import hid                                                        # Windows / Mac need the package
        assert hid.enumerate(cm108.VENDOR, 0) is not None
    monkeypatch.setattr(cm108, 'LINUX', True)
    for n, hid_id in (('hidraw0', '0003:0000046D:0000C52B'), ('hidraw3', '0003:00000D8C:00000012')):
        d = tmp_path / n / 'device'
        d.mkdir(parents=True)
        (d / 'uevent').write_text(f'HID_ID={hid_id}\nHID_NAME=x\n')
    assert cm108.find(str(tmp_path)) == '/dev/hidraw3'                    # not the keyboard dongle
    assert cm108.find(str(tmp_path / 'nope')) == ''


def test_digirig_lite_keys_around_the_audio(tmp_path, monkeypatch):
    """PTT on before the tone, off after it, and the exact bytes Hamlib / Dire Wolf send for GPIO3."""
    import cm108
    import rig
    from config import DEFAULTS
    monkeypatch.setattr(cm108, 'LINUX', True)
    dev = tmp_path / 'hidraw3'
    dev.write_bytes(b'')
    monkeypatch.setattr(cm108, 'find', lambda: str(dev))
    log = []
    real = cm108.ptt

    def ptt(on):
        real(on)
        log.append(dev.read_bytes())
    monkeypatch.setattr(cm108, 'ptt', ptt)
    shown, done = [], threading.Event()
    tx = rig.Transmitter(on_char=shown.append, on_done=done.set)
    monkeypatch.setattr(tx, '_play', lambda mono: log.append('tone'))
    ON, OFF = b'\0\0\4\4\0', b'\0\0\0\4\0'
    tx.configure(None, dict(DEFAULTS, key_method='audio', ptt_method='CM108', ptt_lead_ms=1, ptt_tail_ms=1))
    assert log == [OFF]                                                   # a radio left keyed is released
    del log[:]
    tx.send('E')
    assert done.wait(5)
    assert log[:2] == [ON, 'tone'] and log[2:] and set(log[2:]) == {OFF}
    del log[:]
    done.clear()
    monkeypatch.setattr(cm108, 'find', lambda: '')
    tx.send('E')                                                          # unplugged: says so, sends nothing
    assert done.wait(5)
    assert log == [] and 'DigiRig Lite not found' in ''.join(shown)


def test_old_hamlib_cm108_setup_is_moved_over(tmp_path, monkeypatch):
    import json
    import config
    monkeypatch.setattr(config, 'CFG_PATH', str(tmp_path / 'config.json'))
    (tmp_path / 'config.json').write_text(json.dumps({'hamlib_ptt': 'CM108', 'ptt_method': 'CAT'}))
    c = config.load_cfg()
    assert c['hamlib_ptt'] == 'RIG' and c['ptt_method'] == 'CM108'


def test_zbitx_preset():
    import radios
    from config import DEFAULTS
    cfg = dict(DEFAULTS)
    r = radios.apply_radio(cfg, 'HF Signals zBitx v2', lambda c, k: c.__setitem__('profile', k))
    assert r and cfg['rig_model'] == 3023 and cfg['cat_baud'] == 19200
    assert cfg['key_method'] == 'audio' and cfg['ptt_method'] == 'CAT' and cfg['hamlib_ptt'] == 'RIG'


def test_band_start_is_bottom_of_privileges():
    assert Q.band_start('40M', 'General') == (7026000, True)
    assert Q.band_start('40M', 'Amateur Extra') == (7001000, True)
    assert Q.band_start('80M', 'Technician') == (3526000, True)
    assert Q.band_start('20M', 'Technician') == (14001000, False)     # no Tech CW on 20 m: listen only
    assert Q.band_start('60M', 'General') == (5332000, True)
    for lic in ('Technician', 'General', 'Amateur Extra'):
        for b in Q.BAND_EDGES:
            hz, ok = Q.band_start(b, lic)
            assert Q.cw_allowed(hz, lic)[0] == ok, (lic, b)


def test_ft991_preset():
    import radios
    from config import DEFAULTS
    cfg = dict(DEFAULTS)
    r = radios.apply_radio(cfg, 'Yaesu FT-991 / FT-991A', lambda c, k: c.__setitem__('profile', k))
    assert r and cfg['rig_model'] == 1035 and cfg['cat_baud'] == 38400
    assert cfg['key_method'] == 'serial' and cfg['key_line'] == 'DTR' and cfg['ptt_method'] == 'VOX'
    assert 'tuner' not in r                       # Hamlib's own TUNE op for the FT-991


def test_changes_since():
    from updater import changes_since
    log = ("## ZBM2 CW Tool 3.5.7\n\n- a\n\n## ZBM2 CW Tool 3.5.6\n\n- b\n\n"
           "## ZBM2 CW Tool 3.5.5\n\n- c\n")
    assert [v for v, _ in changes_since('3.5.5', log, '3.5.7')] == ['3.5.7', '3.5.6']
    assert changes_since('3.5.7', log, '3.5.7') == []
    assert changes_since('3.5.6', log, '3.5.7')[0][1] == '- a'
    assert changes_since('3.5.6', open('CHANGELOG.md').read(), '3.5.7')[0][0] == '3.5.7'


def test_expert_mode_qso_flow():
    import qso as Q
    q = Q.QSO('KO6EJV')
    q.expert = True
    for chunk in ['KO6EJV DE W6XX W6XX K ', 'R TNX UR RST 579 579 NAME BOB BOB QTH SAN DIEGO KN ',
                  'TU 73 SK ']:
        q.feed(chunk)
    assert (q.call, q.rst_rcvd, q.name, q.state, q.they_ended) == ('W6XX', '579', 'BOB', 'in_qso', True)
    q2 = Q.QSO('KO6EJV')                       # normal mode: 73 alone doesn't end without our report
    for chunk in ['KO6EJV DE W6XX W6XX K ', 'UR RST 579 NAME BOB KN ', 'TU 73 SK ']:
        q2.feed(chunk)
    assert not q2.they_ended


def test_gridtracker_packets_use_roster_mode():
    import socket
    import gridtracker as G
    rx = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    rx.bind(('127.0.0.1', 0))
    rx.settimeout(2)
    g = G.GridTrackerLink('127.0.0.1', rx.getsockname()[1], True)
    g.status(7030000, 'KO6EJV', 'DM12')
    st = rx.recv(4096)
    g.decode('CQ W1AW FN31', -5, 700)
    de = rx.recv(4096)
    assert b'\x00\x00\x00\x03FT8' in st and b'CW' not in st.split(b'ZBM2-CW')[1][:40]
    assert b'\x00\x00\x00\x01~' in de and b'CQ W1AW FN31' in de
    import datetime as dt
    now = dt.datetime.now(dt.timezone.utc)
    g.qso_logged(dict(call='W1AW', time_on=now, time_off=now))
    assert b'\x00\x00\x00\x02CW' in rx.recv(4096)            # the log still says CW


def test_listen_monitor_plays_pushed_audio_and_refuses_the_radio():
    import numpy as np
    import monitor as M
    m = M.Monitor()
    m.stream, m.on, m.volume, m.fs = object(), True, 0.5, 48000
    m.push(np.ones(600, np.float32)); m.push(np.ones(600, np.float32))
    out = np.zeros((1024, 1), np.float32)
    m._cb(out, 1024, None, None)
    assert np.allclose(out[:1024, 0], 0.5) and m.n == 176
    out[:] = 9
    m._cb(out, 1024, None, None)
    assert np.allclose(out[:176, 0], 0.5) and np.allclose(out[176:, 0], 0)   # underrun -> silence
    for _ in range(40):
        m.push(np.ones(1024, np.float32))                                    # stale audio is dropped
    assert 0 < m.n <= int(m.MAX_S * 48000)
    k = len(m.buf)
    m.on = False
    m.push(np.ones(10, np.float32))
    assert len(m.buf) == k                                                   # muted: nothing queued

    devs = [{'name': 'USB Audio CODEC', 'max_output_channels': 2},          # 0 radio
            {'name': 'LG SMARTGAME+', 'max_output_channels': 2},            # 1 Windows default, locked
            {'name': 'Voicemeeter Input', 'max_output_channels': 2}]        # 2 works

    class Stream:
        def __init__(self, device=None, **k):
            if device == 1:
                raise RuntimeError('Device unavailable')
            self.device = device
        def start(self):
            pass

    class FakeSD:
        OutputStream = Stream
        @staticmethod
        def query_hostapis():
            return [{'name': 'MME', 'default_output_device': 1}]
        @staticmethod
        def query_devices(i=None):
            return devs if i is None else devs[i]
    import sys
    sys.modules['sounddevice'] = FakeSD
    try:
        ok, msg = M.Monitor().start(0, 48000)
        assert not ok and 'transmit' in msg                                  # radio codec picked: refused
        mm = M.Monitor()
        ok, msg = mm.start(None, 48000)
        assert ok and mm.device_index == 2 and 'Voicemeeter' in msg          # default locked -> next speakers
        ok, msg = M.Monitor().start(None, 48000, forbid=2)
        assert not ok and 'LG' in msg                                        # nothing else opens: says so
    finally:
        del sys.modules['sounddevice']


def test_two_meters_band():
    import qso as Q
    from engine import BAND_CW
    assert '2M' in BAND_CW and Q.band_for(144050000) == '2M'
    for lic in Q.LICENSE_CLASSES:
        assert Q.band_start('2M', lic) == (144050000, True)
        assert Q.cw_allowed(144060000, lic)[0]
    assert all(144020000 <= f <= 144100000 for f, _ in Q.open_freqs('2M', 'Technician', []))


def test_world_radio_league_upload():
    import datetime as dt
    import online as ON
    import qso as Q
    q = Q.QSO('KO6EJV')
    q.call, q.rst_rcvd, q.name, q.qth, q.grid = 'W1AW', '579', 'BOB', 'NEWINGTON', 'FN31pr'
    q.time_on = dt.datetime(2026, 11, 28, 21, 5, 9, tzinfo=dt.timezone.utc)
    rec, _, _ = Q.adif_record(q, {'call': 'KO6EJV', 'grid': 'DM12ls'}, 7031000, '599')
    b = ON.wrl_contact(rec, 25)
    assert b['programId'] == 'ZBM2-CW' and b['call'] == 'W1AW' and b['mode'] == 'CW'
    assert b['timestamp'] == {'qsoDate': '20261128', 'timeOn': '210509'}
    assert b['freq'] == 7.031 and b['band'] == '40m' and b['rstSent'] == '599' and b['rstRcvd'] == '579'
    assert b['gridsquare'] == 'FN31pr' and b['myGridsquare'] == 'DM12LS' and b['txPwr'] == '25'
    assert b['stationCallsign'] == 'KO6EJV' and b['name'] == 'BOB'
    assert 'gridsquare' not in ON.wrl_contact(rec.replace('FN31pr', 'XX'))           # bad grid left out
    calls, orig = [], ON._wrl
    for code, j, want in [(201, {}, 'logged'), (409, {'error': {'code': 'DUPLICATE_CONTACT'}}, 'already logged')]:
        ON._wrl = lambda m, p, k, body=None, c=code, jj=j: (calls.append((m, p, body)), (c, jj))[1]
        assert ON.wrl_upload('wrl_live_x', rec) == want
    assert calls[0][:2] == ('POST', '/contacts')
    ON._wrl = lambda m, p, k, body=None: (401, {'error': {'code': 'UNAUTHORIZED'}})
    try:
        ON.wrl_upload('bad', rec)
        assert False
    except RuntimeError as e:
        assert 'API key' in str(e)
    finally:
        ON._wrl = orig


def test_chat_room_shows_their_overs():
    import tempfile
    import time
    from chat import ChatRoom
    r = ChatRoom('KO6EJV', tempfile.mkdtemp())
    out = []
    for chunk in ['KO6EJV DE KJ6BXN ', 'HW CPY? ', 'K ', 'E E T ']:           # static after the K
        seg, who, _ = r.feed(chunk)
        if seg:
            out.append((seg, who))
    assert out == [('KO6EJV DE KJ6BXN HW CPY? K', 'KJ6BXN')] and r.partner == 'KJ6BXN'
    assert r.flush() == (None, '')                                           # leftover static isn't a line
    r.feed('NAME HR BOB QTH LA MESA ')                                       # no K: we key up -> flush
    assert r.flush()[0] == 'NAME HR BOB QTH LA MESA'
    r.feed('FB OM ')
    r.last_rx = time.time() - 5
    assert r.flush(idle_only=True)[0] == 'FB OM'                             # they paused 3 s
    r.feed('TNX ')
    assert r.flush(idle_only=True) == (None, '')                             # still sending


def test_band_conditions_fall_back_to_http():
    import bandcond as B
    import urllib.request
    xml = ('<solar><band name="80m-40m" time="day">Fair</band><band name="80m-40m" time="night">Good</band>'
           '<solarflux>120</solarflux><kindex>2</kindex></solar>')
    tried = []

    class R:
        def __init__(self, b): self.b = b
        def read(self): return self.b
        def __enter__(self): return self
        def __exit__(self, *a): return False

    def fake(req, timeout=10, context=None):
        tried.append(req.full_url)
        if req.full_url.startswith('https'):
            raise OSError('CERTIFICATE_VERIFY_FAILED')
        return R(xml.encode())
    orig = urllib.request.urlopen
    urllib.request.urlopen = fake
    try:
        d = B.fetch()
    finally:
        urllib.request.urlopen = orig
    assert d['bands']['80m-40m'] == ('Fair', 'Good') and tried[-1].startswith('http://')


def test_country_from_callsign():
    import dxcc
    cases = {'KO6EJV': 'United States', 'VE7UF': 'Canada', 'JA1XYZ': 'Japan', 'KH6ABC': 'Hawaii',
             'W1AW/KH6': 'Hawaii', 'DL/W1AW': 'Fed. Rep. of Germany', 'W1AW/6': 'United States',
             'G4ABC': 'England', 'VK2ABC': 'Australia'}
    for call, want in cases.items():
        assert dxcc.country(call) == want, (call, dxcc.country(call))
    assert dxcc.country('') == '' and dxcc.lookup('W1AW')['cont'] == 'NA'
    import datetime as dt
    import qso as Q
    q = Q.QSO('KO6EJV'); q.call = 'JA1XYZ'; q.time_on = dt.datetime.now(dt.timezone.utc)
    assert '<COUNTRY:5>Japan' in Q.adif_record(q, {'call': 'KO6EJV'}, 7030000, '599')[0]


def test_chat_half_copied_call_is_the_same_station():
    import tempfile
    from chat import ChatRoom
    r = ChatRoom('KO6EJV', tempfile.mkdtemp())
    seg, who, new = r.feed('KO6EJV DE KJ6BXN NAME HR STEPHEN K ')
    assert who == 'KJ6BXN' and r.partner == 'KJ6BXN' and new == ['KJ6BXN']
    seg, who, new = r.feed('KO6EJV DE J6BXN PWR HR 100W K ')           # lost the K
    assert who == 'KJ6BXN' and new == [] and set(r.buddies) == {'KJ6BXN'}
    seg, who, new = r.feed('KO6EJV DE KJ6BKN TNX K ')                   # one letter misread
    assert who == 'KJ6BXN' and set(r.buddies) == {'KJ6BXN'}
    seg, who, new = r.feed('CQ DE W6XX K ')                             # a different station stays different
    assert who == 'W6XX' and 'W6XX' in r.buddies


def test_selfsplit_finds_my_own_overs():
    import qso as Q
    sp = Q.SelfSplit('KO6EJV')
    out = sp.feed('CQ CQ DE W6XX K KO6EJV DE W6XX TNX FER CALL K ')
    assert all(not m for _, m in out) and not sp.done                 # all theirs
    out = sp.feed('W6XX DE KO6EJV UR RST 579 NAME DERIC BK ')
    mine = ''.join(t for t, m in out if m)
    assert 'UR RST 579' in mine and 'NAME DERIC' in mine
    assert sp.done == ['DE KO6EJV UR RST 579 NAME DERIC BK']
    out = sp.feed('R TU 599 NAME RICHARD 73 SK ')                         # back to theirs
    assert all(not m for _, m in out)
    q = Q.QSO('KO6EJV')
    q.note_sent(sp.done[0])
    assert q.sent_report


def test_field_grid_nmea_and_sdr_command(tmp_path, monkeypatch):
    import field
    assert field.maidenhead(32.77, -117.02) == 'DM12LS'
    assert field.maidenhead(51.5, -0.12).startswith('IO91')
    ll = field.parse_nmea('$GNGGA,185245.000,3258.23914,N,11704.08061,W,1,12,0.9,168.5,M,-34.6,M,*7E')
    assert abs(ll[0] - 32.9707) < 0.001 and abs(ll[1] + 117.068) < 0.001
    assert field.parse_nmea('$GNGGA,185245.000,,,,,0,0,,,M,,M,*7E') is None
    assert field.parse_nmea('$GNRMC,185245.000,V,,,,,,,,,,N*00') is None
    c = field.SdrSource(7_030_000, 700).cmd()
    assert '-E' in c and 'direct2' in c and str(7_030_000 - 700) in c
    assert 'direct2' not in field.SdrSource(144_050_000, 700).cmd()
    # a fake rtl_fm: audio arrives as float blocks, and retuning restarts it
    if os.name == 'nt':
        return
    fake = tmp_path / 'rtl_fm'
    fake.write_text('#!/bin/sh\nexec head -c 400000 /dev/zero\n')
    fake.chmod(0o755)
    monkeypatch.setenv('PATH', str(tmp_path) + os.pathsep + os.environ['PATH'])
    assert field.rtl_available()
    got = []
    s = field.SdrSource(7_030_000, 700)
    s.start(got.append)
    import time as _t
    _t.sleep(0.5)
    s.tune(7_040_000)
    _t.sleep(0.3)
    s.stop()
    assert got and got[0].dtype == np.float32 and s.freq == 7_040_000


def test_earcons_show_on_screen_even_with_sound_off():
    from earcons import Earcons
    seen = []
    e = Earcons(enabled=False, on_flash=seen.append)
    e.play('your_turn')
    e.play('logged')
    assert seen == ['K  YOUR TURN', 'TU  LOGGED']
    e.visual = False
    e.play('sent')
    assert len(seen) == 2


def test_mac_helpers(monkeypatch, tmp_path):
    import field
    import macos
    import rigcontrol as RC
    on_ac = "Now drawing from 'AC Power'\n -InternalBattery-0 (id=123)\t87%; charging; 0:40 remaining present: true\n"
    assert field.parse_pmset(on_ac) == (87, True)
    assert field.parse_pmset(on_ac.replace('AC Power', 'Battery Power')) == (87, False)
    assert field.parse_pmset("Now drawing from 'AC Power'\n") is None              # desktop Mac

    monkeypatch.setattr(macos, 'MAC', True)
    monkeypatch.setattr(macos, 'BREW', (str(tmp_path),))                            # Finder's bare PATH gets Homebrew
    monkeypatch.setenv('PATH', '/usr/bin')
    monkeypatch.setenv('SSL_CERT_FILE', '')
    macos.prepare()
    assert str(tmp_path) in os.environ['PATH'].split(os.pathsep)
    assert os.path.isfile(os.environ['SSL_CERT_FILE'])

    from serial.tools import list_ports
    P = lambda d, t: type('P', (), {'device': d, 'description': t})()
    monkeypatch.setattr(list_ports, 'comports', lambda: [
        P('/dev/cu.Bluetooth-Incoming-Port', 'n/a'), P('/dev/cu.debug-console', 'n/a'),
        P('/dev/cu.usbserial-110', 'CP2102N USB to UART Bridge Controller')])
    assert [p for p, _ in RC.list_com_ports()] == ['/dev/cu.usbserial-110']
    assert RC.find_digirig()[0] == '/dev/cu.usbserial-110'
