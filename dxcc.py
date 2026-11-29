"""Callsign -> country (DXCC entity), offline, from data/cty.dat.

cty.dat is AD1C's country file (www.country-files.com), the same one WSJT-X and N1MM use. Replace
data/cty.dat with a newer copy any time; the format is read as-is.
"""
import os
import re

_HERE = os.path.dirname(os.path.abspath(__file__))
_DB = None


def _path():
    import sys
    base = getattr(sys, '_MEIPASS', _HERE)
    return os.path.join(base, 'data', 'cty.dat')


def load(path=None):
    """-> (prefixes {pfx: entity}, exact {call: entity}); entity = dict(name, cont, cq, itu, prefix)"""
    global _DB
    pfx, exact = {}, {}
    try:
        text = open(path or _path(), encoding='latin-1').read()
    except OSError:
        _DB = (pfx, exact)
        return _DB
    for block in text.split(';'):
        block = block.strip()
        if not block or ':' not in block:
            continue
        head, _, rest = block.rpartition(':')
        f = [x.strip() for x in head.split(':')]
        if len(f) < 8:
            continue
        ent = {'name': f[0], 'cq': f[1], 'itu': f[2], 'cont': f[3], 'prefix': f[7].lstrip('*')}
        for item in rest.replace('\n', ' ').split(','):
            item = item.strip()
            if not item:
                continue
            core = re.sub(r'\(.*?\)|\[.*?\]|<.*?>|\{.*?\}|~.*?~', '', item).strip()
            if core.startswith('='):
                exact[core[1:].upper()] = ent
            elif core:
                pfx[core.upper()] = ent
    _DB = (pfx, exact)
    return _DB


def _base(call):
    """Which part of a portable call decides the country: DL/W1AW -> DL, W1AW/VE3 -> VE3, W1AW/6 -> W1AW."""
    parts = [p for p in call.split('/') if p]
    if len(parts) == 1:
        return parts[0]
    junk = {'P', 'M', 'MM', 'AM', 'QRP', 'A', 'R', 'B', 'LH', 'J'}
    parts = [p for p in parts if p not in junk and not (len(p) == 1 and p.isdigit())]
    if not parts:
        return call
    if len(parts) == 1:
        return parts[0]
    return min(parts[:2], key=len)               # the shorter piece is the location prefix


def lookup(call):
    """-> entity dict or None"""
    if not call:
        return None
    if _DB is None:
        load()
    pfx, exact = _DB
    c = call.upper().strip()
    if c in exact:
        return exact[c]
    b = _base(c)
    if b in exact:
        return exact[b]
    for n in range(len(b), 0, -1):
        e = pfx.get(b[:n])
        if e:
            return e
    return None


def country(call):
    e = lookup(call)
    return e['name'] if e else ''
