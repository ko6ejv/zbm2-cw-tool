import base64, json, os, subprocess, sys, time
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT); sys.argv[0] = ROOT + '/main.py'
json.dump({'setup_done': True, 'call': 'N0CALL', 'seen_version': '3.9.0', 'tour_done': True, 'rbn_enable': False,
           'mic_offered': True, 'update_check': False, 'cat_backend': 'none'}, open(ROOT + '/config.json', 'w'))
import tkinter as tk
import ui_theme
ui_theme.load_fonts()
r = tk.Tk()
import app as A
a = A.App(r)
print('screen', r.winfo_screenwidth(), r.winfo_screenheight(), 'tk', r.tk.call('info', 'patchlevel'))
def pump(s):
    t = time.time() + s
    while time.time() < t:
        r.update(); time.sleep(.01)
def shot(n, w=None):
    w = w or r
    w.lift(); pump(1.2)
    subprocess.run(['screencapture', '-x', f'/tmp/{n}.png'])
    subprocess.run(['sips', '-s', 'format', 'jpeg', '-s', 'formatOptions', '60', '-Z', '1500', f'/tmp/{n}.png', '--out', f'/tmp/{n}.jpg'], capture_output=True)
    b = base64.b64encode(open(f'/tmp/{n}.jpg', 'rb').read()).decode()
    print(f'IMG {n} BEGIN')
    for i in range(0, len(b), 4000):
        print('IMG', n, b[i:i + 4000])
pump(2); a.eng.freq = 7030000; a.eng.rig_ok = True; a.ui_q.put(('rig', None))
a._update_found({'version': '99.0.0', 'page': 'x', 'setup_url': None, 'setup_name': 'x', 'size': 1}, True)
shot('main')
a.nb.select(1); shot('chat')
w = A.SetupWizard(a); w.step = 2; w.c['profile'] = 'digirig_hf'; w.show(); shot('wiz2', w.w); w.step = 3; w.show(); shot('wiz3', w.w); w.close()
d = A.SettingsDialog(a); pump(.3); [n.select(3) for n in d.w.winfo_children() if n.winfo_class() == 'TNotebook']; shot('settings', d.w)
os._exit(0)
