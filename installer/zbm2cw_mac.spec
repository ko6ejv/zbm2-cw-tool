# ZBM2 CW Tool - Mac app (PyInstaller). Built by tools/build_mac.sh, here and on GitHub Actions.
import glob
import os

ROOT = os.path.dirname(SPECPATH)
R = lambda *p: os.path.join(ROOT, *p)
VERSION = os.environ['ZBM2_VERSION']
HAMLIB = os.environ['ZBM2_HAMLIB_BIN']                 # bin folder of a freshly built Hamlib

datas = [(R(f), '.') for f in ('logo.png', 'logo_big.png', 'logo_small.png', 'icon.png', 'CHANGELOG.md', 'LICENSE')]
datas += [(R('fonts'), 'fonts'), (R('models'), 'models'), (R('data', 'words.txt'), 'data'), (R('data', 'cty.dat'), 'data')]
datas += [(f, 'hamlib/doc') for f in glob.glob(os.path.join(os.path.dirname(HAMLIB), 'share', 'doc', 'hamlib', '*'))]

a = Analysis([R('main.py')], pathex=[ROOT], datas=datas,
             binaries=[(os.path.join(HAMLIB, n), 'hamlib/bin') for n in ('rigctld', 'rigctl')],
             hiddenimports=['app', 'tab_chat', 'tab_contest', 'tab_practice', 'tab_log', 'simulator', 'updater',
                            'bandcond', 'morse_strip', 'rbn', 'dxcc', 'monitor', 'field', 'certifi',
                            'keyring.backends.macOS'])
exe = EXE(PYZ(a.pure), a.scripts, [], exclude_binaries=True, name='ZBM2 CW Tool', console=False, upx=False)
coll = COLLECT(exe, a.binaries, a.datas, name='ZBM2 CW Tool', upx=False)
app = BUNDLE(coll, name='ZBM2 CW Tool.app', icon=R('icon.ico'), bundle_identifier='com.zbm2industries.cwtool',
             version=VERSION, info_plist={
                 # without this line macOS hands the app silence instead of the radio's audio
                 'NSMicrophoneUsageDescription': "ZBM2 CW Tool listens to your radio's sound card (or the "
                                                 'microphone) to decode Morse code. Audio stays on this Mac.',
                 'NSAppSleepDisabled': True,            # keep decoding when the window is behind others
                 'LSMinimumSystemVersion': '14.0',      # numpy / onnxruntime need it
                 'LSApplicationCategoryType': 'public.app-category.utilities',
                 'CFBundleVersion': VERSION,
             })
