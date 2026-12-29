"""Build the Stream Deck plugin: writes manifest.json + icons into streamdeck/com.zbm2.cwtool.sdPlugin,
then packs dist/com.zbm2.cwtool.streamDeckPlugin (double-click it to install into Stream Deck).
    python tools/build_streamdeck.py [version]"""
import json
import os
import sys
import zipfile

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PLUG = os.path.join(HERE, 'streamdeck', 'com.zbm2.cwtool.sdPlugin')
sys.path.insert(0, HERE)

AMBER, BG, TXC = '#ff8c00', '#000000', '#ff3c00'

# uuid suffix, name, tooltip, key lines (big, small), fill
KEYS = [
    ('send', 'Send (F1)', 'Sends what is in the NEXT box', ('SEND', 'F1'), 'acc'),
    ('stop', 'Stop', 'Stops sending right away (Esc)', ('STOP', ''), 'tx'),
    ('cq', 'CQ', 'Calls CQ (F2)', ('CQ', 'call all'), ''),
    ('answer', 'Answer', 'Answers the station you picked (F3)', ('ANSWER', ''), ''),
    ('report', 'Report RST', 'Sends your signal report (F4)', ('REPORT', 'RST'), ''),
    ('73', '73 bye', 'Signs off (F5)', ('73', 'bye'), ''),
    ('agn', 'AGN? repeat', 'Asks them to repeat (F6)', ('AGN?', 'repeat'), ''),
    ('qrs', 'QRS slower', 'Asks them to slow down (F7)', ('QRS', 'slower'), ''),
    ('mycall', 'My call', 'Sends your callsign (F8)', ('MY', 'CALL'), ''),
    ('log', 'Log contact', 'Logs the contact (Ctrl+L)', ('LOG', 'it'), ''),
    ('new', 'New contact', 'Starts a fresh contact (Ctrl+N)', ('NEW', 'contact'), ''),
    ('tune', 'Tune', 'Tunes the radio up or down (step set below)', ('+100', 'TUNE'), ''),
    ('band', 'Band', 'Next band up or down', ('BAND', 'band UP'), ''),
    ('listen', 'Hear radio', 'Hear the radio on this PC: on / muted', ('HEAR', 'MUTED'), ''),
    ('openfreq', 'Clear freq', 'Finds an open spot to call CQ', ('CLEAR', 'FREQ'), ''),
    ('match', 'Match speed', 'Send at their speed: on / off', ('MATCH', 'ON'), ''),
    ('status', 'Status', 'Frequency and who you are working; red ON AIR while sending', ('7.030', 'listening'), ''),
]
# Stream Deck + dials: all four screens together form one live QSO display
DIALS = [
    ('tunedial', 'Tune dial', 'Turn = tune. Push = step 10 / 100 / 1k Hz', 'Tune', 'Step'),
    ('wpmdial', 'Speed dial', 'Turn = your sending speed. Push = match their speed on/off', 'Speed', 'Match'),
    ('banddial', 'Band dial', 'Turn = band. Push = find a clear spot to CQ', 'Band', 'Clear freq'),
    ('voldial', 'Hear radio dial', 'Turn = volume. Push = mute', 'Volume', 'Mute'),
]


def key_svg(big, small, fill, size=144):
    bg = AMBER if fill == 'acc' else TXC if fill == 'tx' else BG
    fg = BG if fill else AMBER
    sub = BG if fill else '#8a5a00'
    sa = min(52, int(124 / max(1, len(big) * 0.8)))
    sb = min(28, int(124 / max(1, len(small) * 0.8))) if small else 0

    def fit(t, sz):
        return ' textLength="124" lengthAdjust="spacingAndGlyphs"' if len(t) * sz * 0.72 > 120 else ''
    t = (f'<svg xmlns="http://www.w3.org/2000/svg" width="{size}" height="{size}" viewBox="0 0 144 144">'
         f'<rect width="144" height="144" rx="14" fill="{bg}"/>'
         f'<rect x="4" y="4" width="136" height="136" rx="12" fill="none" stroke="{AMBER}" stroke-width="4"/>'
         f'<text x="72" y="{70 if small else 88}" font-family="Arial Black, Arial, sans-serif" font-weight="900" '
         f'font-size="{sa}" fill="{fg}" text-anchor="middle"{fit(big, sa)}>{big}</text>')
    if small:
        t += (f'<text x="72" y="114" font-family="Arial, sans-serif" font-weight="700" font-size="{sb}" '
              f'fill="{sub}" text-anchor="middle"{fit(small, sb)}>{small}</text>')
    return t + '</svg>'


def icon_svg(label):
    """List icon: white, simple (Stream Deck tints these)."""
    fs = 11 if len(label) <= 3 else 8 if len(label) <= 5 else 6
    return (f'<svg xmlns="http://www.w3.org/2000/svg" width="20" height="20" viewBox="0 0 20 20">'
            f'<rect x="1" y="1" width="18" height="18" rx="3" fill="none" stroke="#ffffff" stroke-width="1.5"/>'
            f'<text x="10" y="{10 + fs * 0.36:.1f}" font-family="Arial, sans-serif" font-weight="700" '
            f'font-size="{fs}" fill="#ffffff" text-anchor="middle">{label}</text></svg>')


def write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, 'w', encoding='utf-8') as f:
        f.write(text)


def build(version):
    imgs = os.path.join(PLUG, 'imgs')
    actions = []
    for uid, name, tip, (big, small), fill in KEYS:
        write(os.path.join(imgs, f'{uid}.svg'), icon_svg(big[:6]))
        write(os.path.join(imgs, f'{uid}_key.svg'), key_svg(big, small, fill))
        a = {'UUID': f'com.zbm2.cwtool.{uid}', 'Name': name, 'Tooltip': tip, 'Icon': f'imgs/{uid}',
             'Controllers': ['Keypad'], 'States': [{'Image': f'imgs/{uid}_key', 'ShowTitle': False}],
             'UserTitleEnabled': False, 'SupportedInMultiActions': True}
        if uid in ('tune', 'band'):
            a['PropertyInspectorPath'] = f'pi/{uid}.html'
        actions.append(a)
    for uid, name, tip, rot, push in DIALS:
        write(os.path.join(imgs, f'{uid}.svg'), icon_svg(name.split()[0][:5].upper()))
        write(os.path.join(imgs, f'{uid}_key.svg'), key_svg(name.split()[0].upper(), 'dial', ''))
        actions.append({'UUID': f'com.zbm2.cwtool.{uid}', 'Name': name, 'Tooltip': tip, 'Icon': f'imgs/{uid}',
                        'Controllers': ['Encoder'], 'States': [{'Image': f'imgs/{uid}_key'}],
                        'Encoder': {'layout': 'layouts/strip.json',
                                    'TriggerDescription': {'Rotate': rot, 'Push': push, 'Touch': push}},
                        'UserTitleEnabled': False})
    write(os.path.join(imgs, 'category.svg'),
          '<svg xmlns="http://www.w3.org/2000/svg" width="28" height="28" viewBox="0 0 28 28">'
          '<text x="14" y="19" font-family="Arial Black, Arial" font-weight="900" font-size="12" fill="#ffffff" '
          'text-anchor="middle">CW</text></svg>')
    # plugin icon: the skull logo on black, 256 and 512 px
    try:
        from PIL import Image
        src = Image.open(os.path.join(HERE, 'logo_big.png')).convert('RGBA')
        for n, sz in (('plugin', 256), ('plugin@2x', 512)):
            im = Image.new('RGBA', (sz, sz), (0, 0, 0, 255))
            lg = src.copy()
            lg.thumbnail((int(sz * .9), int(sz * .9)))
            im.paste(lg, ((sz - lg.width) // 2, (sz - lg.height) // 2), lg)
            im.save(os.path.join(imgs, n + '.png'))
    except ImportError:
        pass
    manifest = {
        '$schema': 'https://schemas.elgato.com/streamdeck/plugins/manifest.json',
        'UUID': 'com.zbm2.cwtool', 'Name': 'ZBM2 CW Tool', 'Author': 'ZBM2 Industries (KO6EJV)',
        'Description': 'Buttons and dials for the ZBM2 CW Tool: send, stop, CQ, report, 73, log, tune, '
                       'band and speed. Keys show live frequency, callsign and ON AIR. The CW Tool must be running.',
        'URL': 'https://github.com/ko6ejv/zbm2-cw-tool', 'Version': version, 'Icon': 'imgs/plugin',
        'Category': 'ZBM2 CW Tool', 'CategoryIcon': 'imgs/category', 'CodePath': 'bin/plugin.js',
        'Nodejs': {'Version': '20'}, 'SDKVersion': 2, 'Software': {'MinimumVersion': '6.5'},
        'OS': [{'Platform': 'windows', 'MinimumVersion': '10'}, {'Platform': 'mac', 'MinimumVersion': '12'}],
        'Actions': actions,
    }
    write(os.path.join(PLUG, 'manifest.json'), json.dumps(manifest, indent=2) + '\n')
    os.makedirs(os.path.join(HERE, 'dist'), exist_ok=True)
    out = os.path.join(HERE, 'dist', 'com.zbm2.cwtool.streamDeckPlugin')
    with zipfile.ZipFile(out, 'w', zipfile.ZIP_DEFLATED) as z:
        for root, _dirs, files in os.walk(PLUG):
            for fn in files:
                full = os.path.join(root, fn)
                z.write(full, os.path.relpath(full, os.path.dirname(PLUG)))
    return out


if __name__ == '__main__':
    v = sys.argv[1] if len(sys.argv) > 1 else None
    if not v:
        from config import __version__ as av
        v = av
    v = '.'.join((v.split('.') + ['0', '0', '0'])[:4])
    print(build(v))
