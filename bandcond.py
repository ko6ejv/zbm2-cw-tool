"""HF band conditions from N0NBH (hamqsl.com): day/night Good/Fair/Poor for band pairs, plus SFI / K."""
import re
import urllib.request

URL = 'https://www.hamqsl.com/solarxml.php'
URL_PLAIN = 'http://www.hamqsl.com/solarxml.php'      # fallback when a PC can't check the https certificate
PAIRS = ['80m-40m', '30m-20m', '17m-15m', '12m-10m']


def parse(xml):
    """-> {'bands': {'80m-40m': ('Fair', 'Good'), ...}, 'sfi': '87', 'k': '1', 'updated': '...'}"""
    bands = {}
    for name, when, val in re.findall(r'<band name="([^"]+)" time="(day|night)">\s*([^<]*?)\s*</band>', xml):
        d, n = bands.get(name, ('', ''))
        bands[name] = (val, n) if when == 'day' else (d, val)

    def tag(t):
        m = re.search(rf'<{t}>\s*([^<]*?)\s*</{t}>', xml)
        return m.group(1) if m else ''
    return {'bands': {p: bands[p] for p in PAIRS if p in bands}, 'sfi': tag('solarflux'),
            'k': tag('kindex'), 'noise': tag('signalnoise'), 'updated': tag('updated')}


def _ssl_ctx():
    import ssl
    try:
        import certifi                                # bundled CA list: works on PCs with an old cert store
        return ssl.create_default_context(cafile=certifi.where())
    except Exception:
        return ssl.create_default_context()


def fetch(timeout=10):
    """-> parsed conditions. Tries https (system certs, then certifi), then plain http."""
    last = None
    for url, ctx in ((URL, None), (URL, _ssl_ctx()), (URL_PLAIN, None)):
        try:
            req = urllib.request.Request(url, headers={'User-Agent': 'ZBM2-CW-Tool'})
            with urllib.request.urlopen(req, timeout=timeout, context=ctx) as r:
                d = parse(r.read().decode('utf-8', 'replace'))
            if d['bands']:
                return d
            last = RuntimeError('no band data in the reply')
        except Exception as e:
            last = e
    raise last


if __name__ == '__main__':
    print(fetch())
