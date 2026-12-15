"""Raw scan: what a controller sends Windows at the lowest level (HID),
before any driver maps it. A back button the normal controller layer
never shows may still be a bit in here - the first step of a Steam Input
style layer. Reads only; sends nothing.

  python cf_backbuttons.py --rawscan [seconds] [out.txt]
"""
import time


def game_devices():
    """HID devices that look like controllers: usage page 1 (generic
    desktop), usage 4 (joystick) or 5 (gamepad), plus anything whose name
    says it is one."""
    import hid
    out, seen = [], set()
    for d in hid.enumerate():
        name = (d.get("product_string") or "") + " " + (d.get("manufacturer_string") or "")
        looks = (d.get("usage_page") == 1 and d.get("usage") in (4, 5)) or any(
            w in name.lower() for w in ("controller", "gamepad", "joystick", "odin", "ayn", "dualsense", "xbox", "8bitdo", "gamesir"))
        key = (d["vendor_id"], d["product_id"], d.get("path"))
        if looks and key not in seen:
            seen.add(key)
            out.append(d)
    return out


def describe(d):
    return "%s (vendor %04x product %04x, usage page %s usage %s, interface %s)" % (
        d.get("product_string") or "?", d["vendor_id"], d["product_id"], d.get("usage_page"), d.get("usage"), d.get("interface_number"))


def diff_bits(before, after):
    """Which bytes changed, and the bits that flipped: [(index, old, new, bits)]."""
    out = []
    for i in range(max(len(before), len(after))):
        a = before[i] if i < len(before) else None
        b = after[i] if i < len(after) else None
        if a != b:
            bits = []
            if a is not None and b is not None:
                x = a ^ b
                bits = [bit for bit in range(8) if x & (1 << bit)]
            out.append((i, a, b, bits))
    return out


def scan(seconds=15, say=print):
    """Opens every controller-like HID device and reports every change in
    what it sends for `seconds`. Press the back buttons one at a time."""
    import hid
    devices = game_devices()
    if not devices:
        say("No controller-like HID device found. Plug the controller in by USB (Bluetooth works too) and try again.")
        return
    handles = []
    for d in devices:
        try:
            h = hid.device()
            h.open_path(d["path"])
            h.set_nonblocking(True)
            handles.append((d, h))
            say("Watching: " + describe(d))
        except Exception as err:
            say("Couldn't open " + describe(d) + ": " + str(err) + "  (Steam Input or another app may hold it)")
    if not handles:
        return
    say("Press each back button now, one at a time, for %d seconds. Lines show which bytes / bits change." % seconds)
    last = {}
    stable = {}
    end = time.time() + seconds
    while time.time() < end:
        for d, h in handles:
            try:
                data = h.read(64)
            except Exception as err:
                say("read error on %s: %s" % (d.get("product_string"), err))
                continue
            if not data:
                continue
            data = bytes(data)
            key = d["path"]
            prev = last.get(key)
            last[key] = data
            if prev is None:
                say("%s: first report, %d bytes: %s" % (d.get("product_string"), len(data), data.hex(" ")))
                stable[key] = data
                continue
            if data != prev:
                changes = diff_bits(prev, data)
                # (sticks drift: only bytes that jump by more than a little, or any bit flip in a byte that was steady)
                big = [(i, a, b, bits) for i, a, b, bits in changes if a is None or b is None or abs(a - b) > 8 or len(bits) <= 2]
                if big:
                    say("%s: %s" % (d.get("product_string"), ", ".join(
                        "byte %d %s->%s bits %s" % (i, a, b, bits) for i, a, b, bits in big)))
        time.sleep(0.004)
    for _, h in handles:
        try:
            h.close()
        except Exception:
            pass
    say("Done.")
