"""Feetech STS motor line helper. scan: read only.  renumber OLD NEW: writes one motor's number."""
import glob, serial, sys, time

PORT = (glob.glob("/dev/cu.usbmodem*") or [None])[0]

def pkt(i, instr, params=b""):
    body = bytes([i, len(params) + 2, instr]) + params
    return b"\xff\xff" + body + bytes([(~sum(body)) & 0xFF])

def frame(r, i, n):
    j = r.find(b"\xff\xff")
    if j < 0 or len(r) < j + 6 + n: return None
    f = r[j:j + 6 + n]
    if f[2] != i or f[3] != n + 2 or (~sum(f[2:-1])) & 0xFF != f[-1]: return None
    return f[5:5 + n]

def ask(s, i, instr, params=b"", n=0, wait=0.03):
    s.reset_input_buffer(); s.write(pkt(i, instr, params)); s.flush(); time.sleep(wait)
    return frame(s.read(32), i, n)

def read(s, i, addr, n, tries=10):
    vals = []
    for _ in range(tries):
        v = ask(s, i, 2, bytes([addr, n]), n)
        if v is not None: vals.append(int.from_bytes(v, "little"))
    return vals

def scan(s, ids=range(0, 21)):
    found = {}
    for i in ids:
        ok = sum(ask(s, i, 1, wait=0.012) is not None for _ in range(4))
        if ok: found[i] = ok
    return found

def report(s):
    found = scan(s)
    print("motors answering (clean pings out of 4):", found or "none")
    for i in found:
        pos = read(s, i, 56, 2); volts = read(s, i, 62, 1); ident = read(s, i, 5, 1)
        print(f"   number {i}: position clean {len(pos)}/10 {sorted(set(pos))[:4]}, "
              f"volts {len(volts)}/10 {sorted(set(v / 10 for v in volts))[:2]}, stored number {sorted(set(ident))}")
    return found

def renumber(s, old, new):
    found = scan(s)
    if old not in found: sys.exit(f"STOP: no motor answers as {old}. Found {found}")
    if new in found: sys.exit(f"STOP: number {new} is already taken. Found {found}")
    pos = read(s, old, 56, 2)
    if len(pos) < 8: sys.exit(f"STOP: number {old} is not answering cleanly ({len(pos)}/10). More than one motor may share it.")
    for label, i, addr, val in (("unlock", old, 55, 0), ("set number", old, 5, new), ("lock", new, 55, 1)):
        for _ in range(5):
            if ask(s, i, 3, bytes([addr, val])) is not None: break
            time.sleep(0.05)
        time.sleep(0.05)
    after = scan(s)
    ok = new in after and old not in after and sorted(set(read(s, new, 5, 1))) == [new]
    print(f"renumber {old} -> {new}: {'OK' if ok else 'NOT CONFIRMED'}; now answering {after}")
    if not ok: sys.exit(1)

if __name__ == "__main__":
    if PORT is None: sys.exit("board not on USB")
    s = serial.Serial(PORT, 1000000, timeout=0.03); time.sleep(0.2)
    if len(sys.argv) == 4 and sys.argv[1] == "renumber": renumber(s, int(sys.argv[2]), int(sys.argv[3]))
    report(s)
