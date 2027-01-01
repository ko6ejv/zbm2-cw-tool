"""macOS glue (no GUI imports: headless uses it too). Everything here does nothing on Windows and Linux.

prepare()        called once from config.py: lets a double-clicked app find Homebrew programs and check https
load_font(path)  use a bundled font without installing it
hook_app(root)   Cmd+Q and the Dock's Quit close the app properly (stops transmitting first)
"""
import os
import sys

MAC = sys.platform == 'darwin'
BREW = ('/opt/homebrew/bin', '/usr/local/bin', '/opt/local/bin')     # Apple Silicon, Intel, MacPorts


def prepare():
    if not MAC:
        return
    have = os.environ.get('PATH', '').split(os.pathsep)          # Finder starts apps with a bare PATH
    os.environ['PATH'] = os.pathsep.join(have + [p for p in BREW if p not in have and os.path.isdir(p)])
    if not os.environ.get('SSL_CERT_FILE'):                      # Python on a Mac has no CA list of its own
        try:
            import certifi
            os.environ['SSL_CERT_FILE'] = certifi.where()
        except ImportError:
            pass


def load_font(path):
    """Register a font for this process only. -> True when macOS took it."""
    try:
        import ctypes
        cf = ctypes.CDLL('/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation')
        ct = ctypes.CDLL('/System/Library/Frameworks/CoreText.framework/CoreText')
        cf.CFURLCreateFromFileSystemRepresentation.restype = ctypes.c_void_p
        cf.CFURLCreateFromFileSystemRepresentation.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_long,
                                                               ctypes.c_bool]
        cf.CFRelease.argtypes = [ctypes.c_void_p]
        ct.CTFontManagerRegisterFontsForURL.restype = ctypes.c_bool
        ct.CTFontManagerRegisterFontsForURL.argtypes = [ctypes.c_void_p, ctypes.c_uint32, ctypes.c_void_p]
        raw = os.fsencode(path)
        url = cf.CFURLCreateFromFileSystemRepresentation(None, raw, len(raw), False)
        if not url:
            return False
        ok = ct.CTFontManagerRegisterFontsForURL(url, 1, None)       # 1 = this process only
        cf.CFRelease(url)
        return bool(ok)
    except (OSError, AttributeError):
        return False


def open_sound():
    """Audio MIDI Setup: the Mac's per-device input / output levels."""
    import subprocess
    subprocess.Popen(['open', '-a', 'Audio MIDI Setup'])


def hook_app(root, quit_fn):
    if MAC:
        root.createcommand('::tk::mac::Quit', quit_fn)
