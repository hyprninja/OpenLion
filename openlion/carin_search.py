"""CARiN destination search, rebuilt for new road tiles. See docs/vz/29_vz_map_disc.md.

  0x0B country trie (fixed at 0xE00) -> 0x0A country record (fixed at 0x1000). Both are signed, so
  they stay as they are, and the place trie goes where they say it is (carin_country)
  0x0D place trie   entries u32 unit, u8 char, u8 leaf, u16 offset, u16 count, u16 0
  0x0C places       s0 8 B (name, flags, area name, s1 record), s1 20 B (u32 0x0F unit,
                    u16 offset, u16 count, u16 POI offset, u16 POI count, u32 tile,
                    u16 road offset, u16 0); units chained by next/prev at 0x20/0x24
  0x0F street tries same entry format as 0x0D; one slice per place
  0x0E streets      s0 8 B (name, flags, area name, s1 record), s1 4 B (u16 first s2
                    entry, u8 count, u8 has numbers), s2 24 B (i32 x, i32 y: the tile's centre,
                    4 x u16 house numbers, u32 tile, u16 first road, u16 road count)

That is the 2004 disc. Later years have longer headers and records, and from 2007 on the runs of
0x0E are in a table of their own, 0x29 (carin_layout, doc 40). From then on a place also lists which
suburbs its streets are in, by a number that each street has too, and the unit offers no others.

Place record 0 of the first 0x0C unit is ' *': every street in the country, named
"street, suburb". POIs are not rebuilt, so every POI link is empty.
"""
import collections
import struct
import zlib

from . import carin
from . import carin_layout
from . import carin_numbers
from . import carin_tile as ct

MAX_LEAF = 250
UNIT_BYTES = 24000          # estimate; assemble enforces the real 32 KB ceiling
LEAF_BYTES = 20000          # a leaf heavier than this is split by the next letter
MAX_PLACE_LEAF = 309        # the factory's longest run of places under one entry ...
PLACE_LEAF_BYTES = 30000    # ... and what still fits in one unit
# entries per trie unit: 32 KB for streets (0x0F), 24 KB for POIs (0x11), as many as places (0x0D) ever need
TRIE_UNIT_ENTRIES = {0x0D: 2700, 0x0F: 2700, 0x11: 2040}
SUBURBS = b"\1\0"               # a place's list of suburb numbers: one, 0, which all our streets have
PLACE_ENTRY_PACKED = 7          # bytes an entry of the place index takes zipped, at most (6 on our discs)
# a place's other name, for discs whose index of places has a digit in it
OTHER_NAMES = {"seventeen seventy": "1770"}


def _chars(s):
    return s       # names are already normalised by carin_net.ascii_name


# ---- tries --------------------------------------------------------------------

def make_trie(names, lo, hi, depth=0, weight=None, max_weight=None, max_leaf=MAX_LEAF):
    """Sorted names[lo:hi] -> [(char code, leaf, (lo, hi) | children)]. A leaf holds at
    most max_leaf names and, given weight (bytes per name) and max_weight, at most that
    many bytes, so it always fits in one record unit."""
    out, i = [], lo
    while i < hi:
        ch = ord(names[i][depth]) if depth < len(names[i]) else 0
        j = i
        while j < hi and (ord(names[j][depth]) if depth < len(names[j]) else 0) == ch:
            j += 1
        heavy = weight is not None and sum(weight[i:j]) > max_weight
        if ch == 0 or j - i == 1 or (j - i <= max_leaf and not heavy) or (depth >= 8 and not heavy):
            out.append((ch, 1, (i, j)))
        else:
            out.append((ch, 0, make_trie(names, i, j, depth + 1, weight, max_weight, max_leaf)))
        i = j
    return out


def leaves(trie):
    for ch, leaf, v in trie:
        if leaf:
            yield v
        else:
            yield from leaves(v)


class TrieUnit:
    """0x0D / 0x0F: slices of trie entries."""

    def __init__(self, key, table):
        self.key, self.table = key, table
        self.entries = []        # (target key, char, leaf, offset, count)
        self.under = None        # the block as it was, when other countries' entries follow ours (carin_kept)

    def size_bytes(self):
        return len(self.under) if self.under else 0x0C + 12 * len(self.entries)

    def logical(self, addr, unit_header):
        out = bytearray(unit_header) + struct.pack(">HH", 0x0C, len(self.entries))
        for tk, ch, leaf, off, cnt in self.entries:
            out += struct.pack(">IBBHHH", addr(tk), ch, leaf, off, cnt, 0)
        if self.under:
            out[0x08:0x0C] = self.under[0x08:0x0C]
            out += self.under[len(out):]
        return bytes(out)


class TrieWriter:
    """Packs trie slices (sibling lists) into trie units; each slice stays in one unit. The first unit can be
    given its place on the disc, the entries it has room for and what is to follow them (TrieUnit.under)."""

    def __init__(self, table, prefix, pin=None, first_entries=None, under=None):
        self.table, self.prefix, self.pin, self.first_entries, self.under = table, prefix, pin, first_entries, under
        self.units = []

    def _unit_for(self, n):
        cap = self.first_entries if len(self.units) == 1 and self.first_entries else TRIE_UNIT_ENTRIES[self.table]
        if not self.units or len(self.units[-1].entries) + n > cap:
            self.units.append(TrieUnit((self.prefix, len(self.units)), self.table))
            if self.pin and len(self.units) == 1:
                self.units[0].pin, self.units[0].force_zlib, self.units[0].under = self.pin, True, self.under
        return self.units[-1]

    def add(self, trie, leaf_target):
        """leaf_target((lo, hi)) -> (unit key, offset, count). Returns (unit key, offset, count)
        of the top slice."""
        u = self._unit_for(len(trie))
        start = len(u.entries)
        u.entries += [None] * len(trie)
        for k, (ch, leaf, v) in enumerate(trie):
            if leaf:
                tk, off, cnt = leaf_target(v)
                u.entries[start + k] = (tk, ch, 1, off, cnt)
            else:
                sk, soff, scnt = self.add(v, leaf_target)
                u.entries[start + k] = (sk, ch, 0, soff, scnt)
        return u.key, 0x0C + 12 * start, len(trie)

    def add_at(self, place, trie, leaf_target):
        """add, for an index the signed country record speaks of (docs/vz/43): raises unless it is at that place, with as many entries."""
        where = self.add(trie, leaf_target)
        first = self.units[0]
        if where != (first.key, place.offset, place.count) or first.pin != place.pin:
            raise RuntimeError(f"an index has {where[2]} entries at {where[1]:#x} of {where[0]}; the country record says {place}")
        return where


# ---- record units ---------------------------------------------------------------

class RecordUnit:
    """0x0C (places) or 0x0E (streets): s0 name records, s1, (s2), strings."""

    def __init__(self, key, table, layout=carin_layout.ORIGINAL):
        self.key, self.table, self.layout = key, table, layout
        self.recs = []          # (name, flags, area, payload)
        self.next = self.prev = None
        self.ranges = None      # streets, numbers in a table of their own: [(NumberUnit, offset, count)]
        self._strings = None

    def add(self, rec):
        self.recs.append(rec)
        return self.layout.header + 8 * (len(self.recs) - 1)

    def _layout(self):
        n = len(self.recs)
        s1 = self.layout.header + 8 * n
        if self.table == 0x0E:
            s2 = (s1 + self.layout.street_size * n + 3) & ~3        # the unit can't read a longword anywhere else
            if self.layout.numbers_apart:
                nruns = len(self._number_units())
                return n, s1, s2, nruns, s2 + 4 * nruns
            nruns = sum(len(r[3]) for r in self.recs)
            sstart = s2 + 24 * nruns
        else:
            # places: s2 is the POI-link section (s3 on the disc), 12 bytes a link and an end
            # mark; then the brands (s5 on the disc), 12 bytes each, and the lists of suburbs (s7)
            s2 = s1 + self.layout.place_size * n
            nruns = sum(len(r[3][5]) for r in self.recs)
            sstart = self._brand_start(s2, nruns) + 12 * len(self._brands()) + len(self._suburbs())
        return n, s1, s2, nruns, sstart

    def _number_units(self):
        """The units of table 0x29 this unit's streets start in."""
        return sorted({unit.key for unit, _offset, _count in self.ranges})

    @staticmethod
    def _brand_start(links, count):
        return links + 12 * (count + 1) if count else links

    def _brands(self):
        """Every brand list of the unit's places: [(brand, (0x11 unit, offset, count))]."""
        if self.table == 0x0E:
            return []
        return [brand for r in self.recs for _cat, _where, brands in r[3][5] for brand in brands]

    def _suburbs(self):
        return SUBURBS * len(self.recs) if self.layout.suburbs_listed else b""

    def strings(self):
        if self._strings is None:
            pool, out = {}, bytearray()
            named = [(name, area) for name, _f, area, _p in self.recs]
            for names in named + [(brand,) for brand, _where in self._brands()]:
                for s in names:
                    if s and s not in pool:
                        pool[s] = len(out)
                        out += s.encode("ascii", "replace") + b"\0"
            self._strings = (pool, bytes(out))
        return self._strings

    def size_bytes(self):
        return self._layout()[4] + len(self.strings()[1])

    def logical(self, addr, unit_header):
        n, s1, _s2, _nruns, sstart = self._layout()
        s1_size = self.layout.street_size if self.table == 0x0E else self.layout.place_size
        pool, sbytes = self.strings()
        sp = lambda s: sstart + pool[s] if s else 0
        out = bytearray(sstart)
        out[:8] = unit_header
        header = self.layout.header
        struct.pack_into(">HHHH", out, 8, header, n, s1, n)
        struct.pack_into(">II", out, header - 8, addr(self.next) if self.next else 0,
                         addr(self.prev) if self.prev else 0)
        for i, (name, flags, area, _payload) in enumerate(self.recs):
            struct.pack_into(">HHHH", out, header + 8 * i, sp(name), flags, sp(area), s1 + s1_size * i)
        if self.table == 0x0C:
            self._write_places(out, addr, sp)
        elif self.layout.numbers_apart:
            self._write_streets_apart(out, addr)
        else:
            self._write_streets(out, addr)
        return bytes(out) + sbytes

    def _write_streets(self, out, addr):
        _n, s1, s2, nruns, _sstart = self._layout()
        struct.pack_into(">HH", out, 0x10, s2, nruns)
        run = 0
        for i, (_name, _flags, _area, payload) in enumerate(self.recs):
            struct.pack_into(">HBB", out, s1 + self.layout.street_size * i, s2 + 24 * run, len(payload), _numbered(payload))
            for (tile_xy, tkey, roff, cnt, numbers) in payload:
                struct.pack_into(">iiHHHHIHH", out, s2 + 24 * run, *tile_xy, *numbers, addr(tkey), roff, cnt)
                run += 1

    def _write_streets_apart(self, out, addr):
        """s6: the number units. A street says which, where in it its first run is and how many there are."""
        _n, s1, s6, count, _sstart = self._layout()
        struct.pack_into(">HH", out, 0x20, s6, count)
        at = {key: s6 + 4 * k for k, key in enumerate(self._number_units())}
        for key, where in at.items():
            struct.pack_into(">I", out, where, addr(key))
        for i, ((unit, offset, runs), rec) in enumerate(zip(self.ranges, self.recs)):
            struct.pack_into(">HHH", out, s1 + self.layout.street_size * i, at[unit.key], offset | _numbered(rec[3]), runs)

    def _write_places(self, out, addr, sp):
        # s0, s1, s2 empty, s3 = POI links per category (factory layout)
        n, s1, s2, nruns, _sstart = self._layout()
        s5, brands = self._brand_start(s2, nruns), self._brands()
        struct.pack_into(">HH", out, 0x14, s2 if nruns else 0, nruns)
        if brands:
            struct.pack_into(">HH", out, 0x1C, s5, len(brands))
        run = brands_so_far = 0
        for i, (_name, _flags, _area, payload) in enumerate(self.recs):
            trie_key, toff, tcnt, tkey, roff, pois = payload
            first = s2 + 12 * run if pois else 0
            struct.pack_into(">IHHHHIHH", out, s1 + self.layout.place_size * i, addr(trie_key), toff, tcnt, first,
                             len(pois), addr(tkey) if tkey else 0, roff, 0)
            for cat, (pk, po, pc), its_brands in pois:
                # last word: the category's first brand; the next entry's says where they end
                struct.pack_into(">IHHHH", out, s2 + 12 * run, addr(pk), po, pc, cat, s5 + 12 * brands_so_far)
                run += 1
                brands_so_far += len(its_brands)
        if run:
            struct.pack_into(">H", out, s2 + 12 * run + 10, s5 + 12 * brands_so_far)
            for k, (brand, (pk, po, pc)) in enumerate(brands):
                struct.pack_into(">IHHHH", out, s5 + 12 * k, addr(pk), po, pc, sp(brand), 0)
        if self.layout.suburbs_listed:
            s7, lists = s5 + 12 * len(brands), self._suburbs()
            struct.pack_into(">HH", out, 0x24, s7, len(lists))
            out[s7:s7 + len(lists)] = lists
            for i in range(n):
                struct.pack_into(">HH", out, s1 + self.layout.place_size * i + 20, s7 + len(SUBURBS) * i, len(SUBURBS))


def _numbered(runs):
    return any(numbers != carin_numbers.NO_RANGE for *_road, numbers in runs)


class NumberUnit:
    """0x29: the streets' runs one after another, 16 bytes each (four house numbers, u32 tile,
    u16 first road, u16 road count). A street's runs can go on into the next unit."""
    HEADER = 0x14
    MOST_RUNS = 1534            # in one unit (every full one on V14 and V19)

    def __init__(self, number):
        self.key, self.table = ("t29", number), carin_layout.NUMBER_TABLE
        self.runs = []
        self.next = self.prev = None

    def size_bytes(self):
        return self.HEADER + 16 * len(self.runs)

    def logical(self, addr, unit_header):
        out = bytearray(unit_header) + struct.pack(">HHII", self.HEADER, len(self.runs), addr(self.next) if self.next else 0,
                                                   addr(self.prev) if self.prev else 0)
        for (_tile_xy, tkey, roff, cnt, numbers) in self.runs:
            out += struct.pack(">HHHHIHH", *numbers, addr(tkey), roff, cnt)
        return bytes(out)


def number_units(street_units):
    """Table 0x29 for these street units, each told where its streets' runs start."""
    units = [NumberUnit(0)]
    for street_unit in street_units:
        street_unit.ranges = []
        for _name, _flags, _area, runs in street_unit.recs:
            if len(units[-1].runs) == NumberUnit.MOST_RUNS:
                units.append(NumberUnit(len(units)))
            street_unit.ranges.append((units[-1], NumberUnit.HEADER + 16 * len(units[-1].runs), len(runs)))
            for run in runs:
                if len(units[-1].runs) == NumberUnit.MOST_RUNS:
                    units.append(NumberUnit(len(units)))
                units[-1].runs.append(run)
    for a, b in zip(units, units[1:]):
        a.next, b.prev = b.key, a.key
    return units


def pack_records(recs, trie, table, prefix, est, pool=None, layout=carin_layout.ORIGINAL):
    """Sorted records -> record units, every trie leaf inside one unit. Returns
    (new units, leaf_target). With a pool (a dict kept by the caller), consecutive calls
    keep filling the same unit instead of each starting a mostly empty one."""
    units, where = [], {}
    pool = pool if pool is not None else {}
    cur, size = pool.get("cur"), pool.get("size", 0)
    for lo, hi in leaves(trie):
        add = sum(est(recs[i]) for i in range(lo, hi))
        if cur is None or (size + add > UNIT_BYTES and cur.recs):
            cur = RecordUnit((prefix, len(units)), table, layout)
            units.append(cur)
            size = layout.header
        first = None
        for i in range(lo, hi):
            off = cur.add(recs[i])
            first = off if first is None else first
        where[(lo, hi)] = (cur.key, first, hi - lo)
        size += add
    pool["cur"], pool["size"] = cur, size
    return units, where.__getitem__


def pack_places(recs, layout):
    """Sorted place records -> (units of table 0x0C, their trie, leaf_target)."""
    fixed = 8 + layout.place_size + (len(SUBURBS) if layout.suburbs_listed else 0)
    est = lambda r: fixed + sum(12 + 30 * len(brands) for *_list, brands in r[3][5]) + len(r[0]) + len(r[2]) + 2
    names = [name for name, *_rest in recs]
    trie = make_trie(names, 0, len(names), 0, [est(r) for r in recs], PLACE_LEAF_BYTES, MAX_PLACE_LEAF)
    units, leaf_target = pack_records(recs, trie, 0x0C, "t0c", est, layout=layout)
    return units, trie, leaf_target


# ---- build -----------------------------------------------------------------------

def collect(net, tiles):
    """(street, place, state) -> [(tile centre, tile key, first road offset, count, the
    house numbers on them as carin_numbers.search_range gives them)]."""
    streets = collections.defaultdict(list)
    for key, rec in tiles.items():
        if not rec.level.detail:
            continue
        rs = ct.road_size(True)
        x0, y0, w, h = key[1]
        centre = (x0 + w // 2, y0 + h // 2)
        prev, start = None, 0
        numbers = rec.numbers or ()
        order = rec.pieces + [None]
        for i, p in enumerate(order):
            sk = None
            if p is not None:
                st = rec.street_of.get(p.seg)
                if st is not None:
                    nm, _refs, pk, _number_first = rec.streets[st]
                    if nm:
                        sk = (_chars(nm), pk[0] if pk else "", pk[1] if pk else "")
            if sk != prev:
                if prev is not None:
                    streets[prev].append((centre, key, rec.offs[4] + rs * start, i - start,
                                          carin_numbers.search_range(numbers[start:i])))
                prev, start = sk, i
    return streets


def nationwide(streets):
    """Records of the list for the whole country: "street, suburb", and the state too where two
    states have the same pair (none of the factory's 526,724 is there twice)."""
    label = lambda street: f"{street[0]}, {street[1]}" if street[1] else street[0]
    count = collections.Counter(map(label, streets))
    return sorted((label(street), 0x0002, street[2] if count[label(street)] > 1 else "", runs)
                  for street, runs in streets.items())


def first_letters(rows, count):
    """The places, (name, ...) in order, with as many different first letters as the country record says there are,
    one being the " *" of the whole country. A place on a letter too many is still found as "street, place"."""
    letters = collections.Counter(name[0] for name, *_rest in rows)
    if len(letters) + 1 < count:
        rows = rows + [(OTHER_NAMES[name], *rest) for name, *rest in rows if name in OTHER_NAMES]
        letters = collections.Counter(name[0] for name, *_rest in rows)
    if len(letters) + 1 < count:
        raise RuntimeError(f"places start with {len(letters)} different letters; this disc's country record needs {count - 1}")
    kept = {letter for letter, _places in letters.most_common(count - 1)}
    return sorted(row for row in rows if row[0][0] in kept), sorted(row[0] for row in rows if row[0][0] not in kept)


def build(factory, net, tiles, labels, kept, poi_links=None, progress=None):
    """kept: carin_kept.Kept, the other countries' blocks. poi_links: {(place, state): [(category, (0x11
    unit, offset, count), brands)]} from carin_poi."""
    poi_links = poi_links or {}
    layout, wanted = factory.layout, factory.demands.places
    streets = collect(net, tiles)
    by_place = collections.defaultdict(list)
    for (nm, place, state), runs in streets.items():
        by_place[(place, state)].append((nm, runs))
    units = []
    trie_f = TrieWriter(0x0F, "t0f")
    # national list: "street, suburb"
    nat_recs = nationwide(streets)
    nat_names = [name for name, *_rest in nat_recs]
    run_size = 0 if layout.numbers_apart else 24
    est = lambda r: 8 + layout.street_size + run_size * len(r[3]) + len(r[0]) + len(r[2]) + 2
    nat_trie = make_trie(nat_names, 0, len(nat_names), 0, [est(r) for r in nat_recs], LEAF_BYTES)
    nat_units, nat_leaf = pack_records(nat_recs, nat_trie, 0x0E, "t0e-all", est, layout=layout)
    nat_slice = trie_f.add(nat_trie, nat_leaf)
    units += nat_units
    # places
    place_rows = []
    place_pool = {}          # suburbs share street units instead of one each
    all_street_units = list(nat_units)
    for (place, state), lst in sorted(by_place.items()):
        if not place:
            continue
        lst.sort()
        names = [nm for nm, _r in lst]
        recs = [(nm, 0x0002, "", r) for nm, r in lst]
        tr = make_trie(names, 0, len(names), 0, [est(r) for r in recs], LEAF_BYTES)
        pu, pleaf = pack_records(recs, tr, 0x0E, ("t0e", place, state), est, place_pool, layout)
        sl = trie_f.add(tr, pleaf)
        units += pu
        all_street_units += pu
        first_run = lst[0][1][0]
        place_rows.append((_chars(place), state, sl, first_run[1], first_run[2]))
    # merge the many small per-place street units into shared ones is left to zlib;
    # chain all street units for scrolling
    for a, b in zip(all_street_units, all_street_units[1:]):
        a.next, b.prev = b.key, a.key
    if layout.numbers_apart:
        units += number_units(all_street_units)
    place_rows, left_out = first_letters(place_rows, wanted.count)
    if left_out and progress:
        progress(f"places left out of the list of places, one first letter too many: {', '.join(left_out)}")
    p_recs = [(" *", 0x0000, " ", (nat_slice[0], nat_slice[1], nat_slice[2], None, 0, []))]
    p_recs += [(p, 0x0002, st, (sl[0], sl[1], sl[2], tk, ro, poi_links.get((p, st), [])))
               for p, st, sl, tk, ro in place_rows]
    p_units, p_trie, p_leaf = pack_places(p_recs, layout)
    for a, b in zip(p_units, p_units[1:]):
        a.next, b.prev = b.key, a.key
    under = kept.without_ours(factory, wanted.address)
    packed_room = wanted.pages * carin.PAGE - (len(zlib.compress(under, 9)) if under else 0)
    room = min(packed_room // PLACE_ENTRY_PACKED, kept.room(wanted.address) or packed_room)
    trie_d = TrieWriter(0x0D, "t0d", wanted.pin, room, under)
    trie_d.add_at(wanted, p_trie, p_leaf)
    units = trie_d.units + p_units + trie_f.units + units
    return units
