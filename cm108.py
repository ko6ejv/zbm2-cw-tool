"""Push-to-talk on a USB sound chip's GPIO pin (C-Media CM108 family), e.g. the DigiRig Lite.

The DigiRig Lite has no COM port: its PTT switch hangs on GPIO3 of the sound chip and is worked with a
5-byte USB HID report. Same report as Hamlib and Dire Wolf send. Each call opens, writes and closes, so
unplugging and replugging is fine (the pin keeps its state after the close).
Linux writes to /dev/hidrawN directly; Windows and Mac go through the hidapi package.
"""
import glob
import os
import sys

VENDOR = 0x0D8C                            # C-Media
GPIO3 = 1 << 2
LINUX = sys.platform.startswith('linux')
ALLOW_CMD = 'bash ' + os.path.join(os.path.dirname(os.path.abspath(__file__)), 'tools', 'allow_ptt.sh')


def report(on):
    """report number, 0, output values, direction mask (1 = output), 0"""
    return bytes([0, 0, GPIO3 if on else 0, GPIO3, 0])


def find(sysfs='/sys/class/hidraw'):
    """Path of the first C-Media sound chip's HID side, or '' when none is plugged in."""
    if LINUX:
        for d in sorted(glob.glob(os.path.join(sysfs, 'hidraw*'))):
            try:
                with open(os.path.join(d, 'device', 'uevent')) as f:
                    if f':{VENDOR:08X}:' in f.read().upper():        # HID_ID=0003:00000D8C:00000012
                        return '/dev/' + os.path.basename(d)
            except OSError:
                pass
        return ''
    try:
        import hid
        return next((d['path'].decode() for d in hid.enumerate(VENDOR, 0)), '')
    except Exception:
        return ''


def status():
    """-> (state, path): 'ok', 'denied' (Linux: needs tools/allow_ptt.sh once) or 'missing'"""
    path = find()
    if not path:
        return 'missing', ''
    if LINUX and not os.access(path, os.W_OK):
        return 'denied', path
    return 'ok', path


def ptt(on):
    """Key / unkey. Raises RuntimeError with what to do about it."""
    path = find()
    if not path:
        raise RuntimeError('DigiRig Lite not found - plug it in')
    try:
        if LINUX:
            fd = os.open(path, os.O_WRONLY)
            try:
                os.write(fd, report(on))
            finally:
                os.close(fd)
        else:
            import hid
            d = hid.device()
            d.open_path(path.encode())
            try:
                if d.write(report(on)) < 0:
                    raise OSError('write failed')
            finally:
                d.close()
    except PermissionError:
        raise RuntimeError(f'not allowed to work the DigiRig Lite PTT - run once in a terminal: {ALLOW_CMD}')
    except OSError as e:
        raise RuntimeError(f'DigiRig Lite PTT: {e}')
