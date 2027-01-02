"""Codec 0x0E on CARiN street tiles (table 0x00): VDO's own packing, read and written.

See docs/vz/33_codec_0x0e.md for the format. Every genuine disc packs its street tiles this way, and
hardly ever any other (2 of 5,952 on the 2004 one).

    from openlion import carin, carin_codec_e
    raw = db[u.off:u.off + u.size]
    model = carin_codec_e.decode_street(raw, u.logical)
    plain = carin_codec_e.to_plain(model, raw[:8])
    raw[8:] == carin_codec_e.encode_street(model) + padding         # all 5,950 of the 2004 disc
    body = carin_codec_e.pack_street(plain)                         # a tile of ours

Everything in the stream is most significant bit first. Most record fields are "explicit or same as
the previous record": one flag bit, then the value only if the flag is 1.
"""
import struct

HDR = 0x74
MARKER = "0000000000000000" "1" "0000000000001101" "1" "0000000000000000" "1"


UNUSED = b"A"                                       # an unused dictionary slot


class CannotPack(ValueError):
    """The packing has no way to write this tile."""


class Bits:
    def __init__(self, data: bytes):
        self.b = "".join(f"{x:08b}" for x in data)
        self.p = 0

    def u(self, n: int) -> int:
        if n == 0:
            return 0
        if self.p + n > len(self.b):
            raise ValueError("codec 0x0E stream ran out")
        v = int(self.b[self.p:self.p + n], 2)
        self.p += n
        return v

    def flag(self) -> bool:
        return self.u(1) == 1

    def coord(self, prev: int, w: int) -> int:
        """'0' + w bits: prev + v; '10' + w bits: prev - v; '11' + 16 bits: absolute."""
        if not self.flag():
            return prev + self.u(w)
        if not self.flag():
            return prev - self.u(w)
        return self.u(16)


def decode_street(unit: bytes, logical_pages: int, tail: bool = True) -> dict:
    """unit: the unit's bytes on disc (header included). Returns a dict model."""
    b = unit.rstrip(b"\0")
    secs = [struct.unpack_from(">HH", b, 8 + 4 * i) for i in range(15)]
    n = [c for _o, c in secs]
    p0, p1 = b[HDR], b[HDR + 1]
    q = HDR + 2
    s3 = bytes(b[q:q + 32]); q += 32
    s9 = bytes(b[q:q + 8 * n[9]]); q += 8 * n[9]
    s10 = bytes(b[q:q + 8 * n[10]]); q += 8 * n[10]
    r = Bits(b[q:] + bytes(n[4] // 8 + 8))         # trailing zero flags were trimmed with the padding
    P = (logical_pages * 512 - 1).bit_length()      # width of an in-tile byte offset
    W4, W7 = n[4].bit_length(), max(1, n[7].bit_length())
    W10, Ws = max(1, n[10].bit_length()), (n[2] - 1).bit_length()
    m = dict(secs=secs, p0=p0, p1=p1, P=P, s3=s3, s9=s9, s10=s10, header=bytes(b[:HDR]),
             logical_pages=logical_pages)

    # -- name hierarchy s0, s1, s2: (str2, parent, str); short form repeats str2/parent --
    def name_records(count):
        out, str2, parent = [], 0, 0
        for _ in range(count):
            if r.flag():
                str2, parent = r.u(P), r.u(P - 1) * 2
            out.append(dict(str=r.u(P), str2=str2, parent=parent))
        return out
    m["s0"], m["s1"], m["s2"] = name_records(n[0]), name_records(n[1]), name_records(n[2])

    # -- roads, then the closing record ---------------------------------------------------
    roads, ptrs, cls, sh, srec = [], (0, 0, 0), (0, 0, 0), 0, 0
    for _ in range(n[4]):
        if r.flag():
            ptrs = (r.u(W10), r.u(1), r.u(1))       # indices into s10, s11, s12
        if r.flag():
            cls = (r.u(16), r.u(16), r.u(16))       # class, flags, attributes
        rd = dict(p10=ptrs[0], cls=cls[0], fl=cls[1], attr=cls[2],
                  A=r.u(P - 2) * 4, B=r.u(P - 1) * 4, x=r.u(1))
        if r.flag():
            sh = r.u(W7)
        rd.update(sh=sh, nA=r.u(W4), nB=r.u(W4))    # road indices; n4 = none
        rd["id"] = r.u(32) if r.flag() else r.u(16 + p0)
        if r.flag():
            srec = r.u(Ws)
        rd["srec"] = srec                           # index of the s2 record
        roads.append(rd)
    if r.flag():
        ptrs = (r.u(W10), r.u(1), r.u(1))
    if r.flag():
        sh = r.u(W7)
    m["roads"], m["fence"] = roads, dict(p10=ptrs[0], sh=sh)

    # -- nodes: s5 then s6; each section starts with an absolute 16 + 16 bit position -----
    nodes, fl, x, y = [], 0, 0, 0
    for k in range(n[5] + n[6]):
        if r.flag():
            fl = r.u(8) << 8 | r.u(3)               # the high byte, then the lowest 3 bits
        if k in (0, n[5]):
            x, y = r.u(16), r.u(16)
        else:
            x, y = r.coord(x, p1), r.coord(y, p1)
        nd = dict(x=x, y=y, flags=fl, first_road=r.u(W4))
        if k >= n[5]:
            nd["neighbour"], nd["partner"] = r.u(32), r.u(16)
        nodes.append(nd)
    m["s5"], m["s6"] = nodes[:n[5]], nodes[n[5]:]

    # -- shape points: x, y, 3 flag bits ---------------------------------------------------
    pts = []
    for k in range(n[7]):
        if k == 0:
            x, y = r.u(16), r.u(16)
        else:
            x, y = r.coord(x, p1), r.coord(y, p1)
        pts.append((x, y, r.u(3)))
    m["s7"] = pts
    m["structure_end"] = r.p
    if tail and n[14]:
        try:
            m["tail"] = _tail(r, n, P)
        except ValueError as e:
            m["tail_error"] = str(e)
    return m


# String text: one fixed prefix code for the whole disc (doc 33). Short codes for the 14
# commonest characters, then 9-bit groups: a prefix and a 3/4/5-bit index.
SHORT = {"000": b"a", "001": b"e", "0100": b"s", "0101": b"t", "0110": b"r", "0111": b"\0",
         "10000": b" ", "10001": b"d", "10010": b"g", "10011": b"h", "10100": b"i",
         "10101": b"l", "10110": b"n", "10111": b"o"}
PUNCT = {4: b",", 6: b"."}                         # 110101 + 3 bits; others never seen


def _text(r: Bits, dictionary, nbytes: int) -> bytes:
    """Decode nbytes of string text. Raises ValueError on a code never seen on the disc."""
    out = bytearray()
    while len(out) < nbytes:
        for code, ch in SHORT.items():
            if r.b.startswith(code, r.p):
                r.p += len(code)
                out += ch
                break
        else:
            if r.b.startswith("110100", r.p):         # dictionary slot 1-6, 7 = apostrophe
                r.p += 6
                k = r.u(3)
                if 1 <= k <= 6:
                    out += dictionary[k - 1]
                elif k == 7:
                    out += b"'"
                else:
                    raise ValueError("string code 110100 000")
            elif r.b.startswith("110101", r.p):       # punctuation
                r.p += 6
                k = r.u(3)
                if k not in PUNCT:
                    raise ValueError(f"string code 110101 {k:03b}")
                out += PUNCT[k]
            elif r.b.startswith("11011", r.p):        # digit
                r.p += 5
                k = r.u(4)
                if k > 9:
                    raise ValueError(f"string code 11011 {k:04b}")
                out += b"%d" % k
            elif r.b.startswith("1111", r.p):         # any letter by number, a = 1
                r.p += 4
                k = r.u(5)
                if not 1 <= k <= 26:
                    raise ValueError(f"string code 1111 {k:05b}")
                out.append(0x60 + k)
            else:
                raise ValueError(f"string code {r.b[r.p:r.p + 9]} not known")
    if len(out) != nbytes:
        raise ValueError("a dictionary entry ran past the end of the string table")
    return bytes(out)


def _tail(r: Bits, n, P) -> dict:
    t = dict(strings_start=r.u(P), strings_end=r.u(P))
    t["dictionary"] = [bytes(r.u(7) for _ in range(r.u(5))) for _ in range(6)]
    # all strings in table order, each with its NUL; strings_end is the last NUL
    t["strings"] = _text(r, t["dictionary"], t["strings_end"] + 1 - t["strings_start"])
    # s0 word 1, explicit-or-previous: on every factory tile 0, 13, 0 (the MARKER bits)
    if not r.b.startswith("1" + MARKER, r.p):
        raise ValueError("no s0 column after the string block")
    t["s0_word1"], v = [], 0
    for _ in range(n[0]):
        if r.flag():
            v = r.u(16)
        t["s0_word1"].append(v)
    r.p += 1                                        # the MARKER's last bit: the next column's flag
    if r.u(n[4] + 1):
        raise ValueError("per-road column is not all 'same'")
    entries, ptr, hi, lo = [], 0, 0, 0
    for _ in range(n[14]):
        if r.flag():
            ptr = r.u(P)
        if r.flag():
            hi = r.u(8)
        if r.flag():
            lo = r.u(5)
        entries.append((ptr, hi << 8 | lo))
    t["s14"] = entries
    s2, d3, d4, v3, v4 = [], 0, 0, 0, 0
    for _ in range(n[2]):                           # deltas; flag 0 repeats the last delta
        if r.flag():
            d3 = r.u(P - 1) * 2
        if r.flag():
            d4 = r.u(P - 1) * 2
        v3, v4 = v3 + d3, v4 + d4
        s2.append((v3, v4))
    t["s2_entries"] = s2
    t["s1_entries"] = [(r.u(P - 1) * 2, r.u(P - 1) * 2) for _ in range(n[1])]
    t["s0_entries"] = [r.u(P - 1) * 2 for _ in range(n[0])]
    # road word +24, per road and the closing record: two 0 bits, then explicit-or-previous
    # 16-bit values (slip-road type 0x100/0x200/0x300 and the rare 0x400 / 0x1000, doc 32)
    if r.u(2):
        raise ValueError("unexpected bits before the +24 column")
    x24, v = [], 0
    for _ in range(n[4] + 1):
        if r.flag():
            v = r.u(16)
        x24.append(v)
    t["x24"] = x24
    if r.b[r.p:].strip("0"):
        raise ValueError("bits left after the +24 column")
    return t


def to_plain(model: dict, unit_header: bytes) -> bytes:
    """Lay a decoded street tile out as the plain tile bytes (what carin.decode() gives
    for a stored or zlib unit): unit header, sections in the factory order, strings.

    Every pointer is rebuilt from the section offsets in the tile's own plain header, and
    carin_tile.layout() must land on exactly those offsets (checked here)."""
    from . import carin_tile as ct
    secs = model["secs"]
    O = [o for o, _c in secs]
    n = [c for _o, c in secs]
    t = model["tail"]
    hdr = model["header"]
    x0, y0, x1, y1 = struct.unpack_from(">iiii", hdr, 0x44)
    tile = ct.Tile(True, (x0, y0, x1, y1), bytes(hdr[0x54:HDR]))

    def node_off(k):
        return O[5] + 8 * k if k < n[5] else O[6] + 16 * (k - n[5])

    def rec(i, s, k):
        r = model[s][k]
        if s == "s0":                                  # country: (str, 13, entry, 0, 0)
            return struct.pack(">5H", r["str"], t["s0_word1"][k], t["s0_entries"][k], 0, 0)
        e3, e4 = t[s + "_entries"][k]
        return struct.pack(">5H", r["str"], r["str2"], r["parent"], e3, e4)
    tile.s0 = [rec(0, "s0", k) for k in range(n[0])]
    tile.s1 = [rec(1, "s1", k) for k in range(n[1])]
    tile.s2 = [rec(2, "s2", k) for k in range(n[2])]
    tile.s3 = model["s3"]

    road_off = lambda k: 0 if k >= n[4] else O[4] + 32 * k      # n4 = none
    roads = bytearray()
    for k, r in enumerate(model["roads"]):
        roads += struct.pack(">HHHHHHIHHHHHHHH",
                             r["A"], r["B"], O[7] + 6 * r["sh"], road_off(r["nA"]), road_off(r["nB"]),
                             r["cls"], r["id"], r["fl"], O[10] + 8 * r["p10"], O[11], O[12],
                             t["x24"][k], O[2] + 10 * r["srec"], r["attr"], O[13])
    f = model["fence"]
    roads += struct.pack(">HHHHHHIHHHHHHHH", 0, 0, O[7] + 6 * f["sh"], 0, 0, 0, 0, 0,
                         O[10] + 8 * f["p10"], O[11], O[12], t["x24"][n[4]], 0, 0, O[13])
    tile.roads, tile.nroads = bytes(roads), n[4]

    tile.s5 = b"".join(struct.pack(">HHHH", d["x"], d["y"], road_off(d["first_road"]), d["flags"])
                       for d in model["s5"])
    tile.s6 = b"".join(struct.pack(">HHHHIHH", d["x"], d["y"], road_off(d["first_road"]), d["flags"],
                                   d["neighbour"], d["partner"], 0) for d in model["s6"])
    tile.s7 = b"".join(struct.pack(">HHH", x, y, z << 8) for x, y, z in model["s7"])
    tile.s9, tile.s10 = model["s9"], model["s10"]
    tile.n5, tile.n6, tile.n7, tile.n8, tile.n9, tile.n10 = n[5], n[6], n[7], 0, n[9], n[10]
    tile.names = list(t["s14"])
    tile.strings = t["strings"]
    offs, _end = ct.layout(tile)
    if offs != O:
        raise ValueError(f"plain layout {offs} differs from the header's {O}")
    out = ct.write(tile, unit_header[:8])
    if len(out) > model["logical_pages"] * 512:
        raise ValueError("plain tile is larger than the unit's stated size")
    return out


class Writer:
    """Bits, most significant first."""

    def __init__(self):
        self.parts = []

    def u(self, value, width):
        if width:
            if not 0 <= value < 1 << width:
                raise CannotPack(f"{value} doesn't fit in {width} bits")
            self.parts.append(format(value, f"0{width}b"))

    def changed(self, value, previous, *widths):
        """One flag bit, then the value (a tuple of fields) only if it isn't the previous one."""
        if value == previous:
            self.parts.append("0")
        else:
            self.parts.append("1")
            for v, w in zip(value, widths):
                self.u(v, w)
        return value

    def coordinate(self, value, previous, width):
        step = value - previous
        if 0 <= step < 1 << width:
            self.parts.append("0")
            self.u(step, width)
        elif 0 < -step < 1 << width:
            self.parts.append("10")
            self.u(-step, width)
        else:
            self.parts.append("11")
            self.u(value, 16)

    def data(self):
        bits = "".join(self.parts)
        bits += "0" * (-len(bits) % 8)
        return int(bits, 2).to_bytes(len(bits) // 8, "big") if bits else b""


def encode_street(m):
    """decode_street backwards: the packed unit's bytes from its 0x08 on, header left out."""
    n = [c for _o, c in m["secs"]]
    P, p0, p1, t = m["P"], m["p0"], m["p1"], m["tail"]
    W4, W7 = n[4].bit_length(), max(1, n[7].bit_length())
    W10, Ws = max(1, n[10].bit_length()), (n[2] - 1).bit_length()
    w = Writer()
    for s in ("s0", "s1", "s2"):
        last = None
        for r in m[s]:
            last = w.changed((r["str2"], r["parent"] >> 1), last, P, P - 1)
            w.u(r["str"], P)
    ptrs = cls = sh = srec = None
    for r in m["roads"]:
        ptrs = w.changed((r["p10"], 0, 0), ptrs, W10, 1, 1)
        cls = w.changed((r["cls"], r["fl"], r["attr"]), cls, 16, 16, 16)
        w.u(r["A"] >> 2, P - 2)
        w.u(r["B"] >> 2, P - 1)
        w.u(0, 1)
        sh = w.changed((r["sh"],), sh, W7)
        w.u(r["nA"], W4)
        w.u(r["nB"], W4)
        short = r["id"] < 1 << 16 + p0
        w.u(0 if short else 1, 1)
        w.u(r["id"], 16 + p0 if short else 32)
        srec = w.changed((r["srec"],), srec, Ws)
    w.changed((m["fence"]["p10"], 0, 0), ptrs, W10, 1, 1)
    w.changed((m["fence"]["sh"],), sh, W7)
    flags, x, y = None, 0, 0
    for k, d in enumerate(m["s5"] + m["s6"]):
        flags = w.changed((d["flags"] >> 8, d["flags"] & 7), flags, 8, 3)
        if k in (0, n[5]):
            w.u(d["x"], 16)
            w.u(d["y"], 16)
        else:
            w.coordinate(d["x"], x, p1)
            w.coordinate(d["y"], y, p1)
        x, y = d["x"], d["y"]
        w.u(d["first_road"], W4)
        if k >= n[5]:
            w.u(d["neighbour"], 32)
            w.u(d["partner"], 16)
    for k, (px, py, mark) in enumerate(m["s7"]):
        if k == 0:
            w.u(px, 16)
            w.u(py, 16)
        else:
            w.coordinate(px, x, p1)
            w.coordinate(py, y, p1)
        x, y = px, py
        w.u(mark, 3)
    w.u(t["strings_start"], P)
    w.u(t["strings_end"], P)
    for entry in t["dictionary"]:
        w.u(len(entry), 5)
        for c in entry:
            w.u(c, 7)
    w.parts.append(text_bits(t["strings"], t["dictionary"]))
    last = None                     # the first of these is written even when it is 0
    for v in t["s0_word1"]:
        last = w.changed((v,), last, 16)
    w.parts.append("1" + "0" * (n[4] + 1))
    ptr = high = low = None
    for p, f in t["s14"]:
        ptr = w.changed((p,), ptr, P)
        high = w.changed((f >> 8,), high, 8)
        low = w.changed((f & 0x1F,), low, 5)
    v3 = v4 = 0
    d3 = d4 = None
    for a, b in t["s2_entries"]:
        d3 = w.changed((a - v3 >> 1,), d3, P - 1)
        d4 = w.changed((b - v4 >> 1,), d4, P - 1)
        v3, v4 = a, b
    for a, b in t["s1_entries"]:
        w.u(a >> 1, P - 1)
        w.u(b >> 1, P - 1)
    for a in t["s0_entries"]:
        w.u(a >> 1, P - 1)
    w.u(0, 2)
    last = None
    for v in t["x24"]:
        last = w.changed((v,), last, 16)
    return m["header"][8:HDR] + bytes((p0, p1)) + m["s3"] + m["s9"] + m["s10"] + w.data()


LETTER_CODES = {v[0]: k for k, v in SHORT.items()}
LETTER_CODES.update({v[0]: "110101" + format(k, "03b") for k, v in PUNCT.items()})
LETTER_CODES[ord("'")] = "110100111"
LETTER_CODES.update({0x30 + d: "11011" + format(d, "04b") for d in range(10)})
for _c in range(1, 27):
    LETTER_CODES.setdefault(0x60 + _c, "1111" + format(_c, "05b"))


def text_bits(text, dictionary):
    entries = [(e, "110100" + format(k + 1, "03b")) for k, e in enumerate(dictionary) if e != UNUSED]
    out, i = [], 0
    while i < len(text):
        for e, code in entries:
            if text.startswith(e, i):
                out.append(code)
                i += len(e)
                break
        else:
            if text[i] not in LETTER_CODES:
                raise CannotPack(f"no code for {chr(text[i])!r}")
            out.append(LETTER_CODES[text[i]])
            i += 1
    return "".join(out)


def from_plain(plain):
    """The model decode_street and encode_street use, from a plain street tile."""
    from . import carin_tile as ct
    tile = ct.parse(plain, True)
    secs = [struct.unpack_from(">HH", plain, 8 + 4 * i) for i in range(15)]
    start = [o for o, _c in secs]
    n = [c for _o, c in secs]
    road = lambda o: (o - start[4]) // 32 if o else n[4]
    P = (len(plain) - 1).bit_length()
    m = dict(secs=secs, P=P, s3=tile.s3, s9=tile.s9, s10=tile.s10, header=bytes(plain[:HDR]),
             logical_pages=len(plain) // 512)
    s0, s1, s2 = ([struct.unpack(">5H", r) for r in getattr(tile, s)] for s in ("s0", "s1", "s2"))
    m["s0"] = [dict(str=r[0], str2=0, parent=0) for r in s0]
    m["s1"], m["s2"] = ([dict(str=r[0], str2=r[1], parent=r[2]) for r in s] for s in (s1, s2))
    rows = [struct.unpack_from(">HHHHHHIHHHHHHHH", tile.roads, 32 * k) for k in range(n[4] + 1)]
    m["roads"] = [dict(A=r[0], B=r[1], sh=(r[2] - start[7]) // 6, nA=road(r[3]), nB=road(r[4]), cls=r[5], id=r[6],
                       fl=r[7], p10=(r[8] - start[10]) // 8, srec=(r[12] - start[2]) // 10, attr=r[13], x=0)
                  for r in rows[:-1]]
    m["fence"] = dict(p10=(rows[-1][8] - start[10]) // 8, sh=(rows[-1][2] - start[7]) // 6)
    m["s5"] = [dict(x=x, y=y, first_road=road(r), flags=f) for x, y, r, f in struct.iter_unpack(">4H", tile.s5)]
    m["s6"] = [dict(x=x, y=y, first_road=road(r), flags=f, neighbour=a, partner=p)
               for x, y, r, f, a, p, _ in struct.iter_unpack(">4HIHH", tile.s6)]
    m["s7"] = [(x, y, mark >> 8) for x, y, mark in struct.iter_unpack(">3H", tile.s7)]
    text = start[14] + 4 * n[14]
    m["tail"] = dict(strings_start=text, strings_end=text + len(tile.strings) - 1, strings=tile.strings,
                     dictionary=choose_dictionary(tile.strings), s0_word1=[r[1] for r in s0],
                     s0_entries=[r[2] for r in s0], s1_entries=[r[3:] for r in s1], s2_entries=[r[3:] for r in s2],
                     s14=tile.names, x24=[r[11] for r in rows])
    m["p0"], m["p1"] = choose_widths(m)
    return m


LENGTH_WIDTHS, STEP_WIDTHS = range(4, 16), range(5, 13)       # what the original's tiles use


def choose_widths(m):
    """(p0, p1) that pack the road lengths and the coordinates smallest."""
    lengths = [r["id"].bit_length() for r in m["roads"]]
    p0 = min(LENGTH_WIDTHS, key=lambda w: sum(16 + w if b <= 16 + w else 32 for b in lengths))
    steps = [b[i] - a[i] for pts in ([(d["x"], d["y"]) for d in m["s5"]], [(d["x"], d["y"]) for d in m["s6"]], m["s7"])
             for a, b in zip(pts, pts[1:]) for i in (0, 1)]
    p1 = min(STEP_WIDTHS, key=lambda w: sum(18 if abs(s) >> w else w + 1 + (s < 0) for s in steps))
    return p0, p1


SLOTS, SLOT_BITS = 6, 9         # dictionary entries in a tile, bits to name one
HOLE = 0xFF                     # stands where a fragment was taken out: no string has it


def choose_dictionary(text):
    """Six fragments that save the most, each chosen with the ones before it already taken out."""
    bits = lambda s: sum(len(LETTER_CODES.get(c, "")) for c in s)
    chosen, rest = [], text
    for _ in range(SLOTS):
        counts = {}
        for size in (3, 4, 5, 6):
            for i in range(len(rest) - size + 1):
                s = rest[i:i + size]
                if HOLE not in s:
                    counts[s] = counts.get(s, 0) + 1
        best = max(sorted(counts), key=lambda s: counts[s] * (bits(s) - SLOT_BITS) - 5 - 7 * len(s), default=None)
        if best is None or counts[best] * (bits(best) - SLOT_BITS) <= 5 + 7 * len(best):
            break
        chosen.append(best)
        rest = rest.replace(best, bytes([HOLE]))
    return sorted(chosen, key=lambda s: (-len(s), s)) + [UNUSED] * (SLOTS - len(chosen))


def pack_street(plain):
    """A plain street tile packed the original's way: its bytes from 0x08 on. CannotPack where the packing
    can't say what the tile does: what was written is unpacked again and has to be the same tile."""
    m = from_plain(plain)
    if not m["tail"]["s14"]:
        raise CannotPack("no names: the original never packs such a tile")
    packed = encode_street(m)
    try:
        again = to_plain(decode_street(plain[:8] + packed, m["logical_pages"]), plain[:8])
    except (KeyError, ValueError) as e:
        raise CannotPack(f"doesn't unpack: {e}")
    again = again.ljust(len(plain), b"\0")
    if again != plain:
        at = next(i for i, (a, b) in enumerate(zip(again, plain)) if a != b)
        raise CannotPack(f"byte {at:#x} has no place in the packing")
    return packed
