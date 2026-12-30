"""The wording of the signs over motorway exits and other forks, from OpenStreetMap's destination tags.

The factory cards have a sign on the road piece it points into, where that piece leaves the fork: one record
for road names and numbers, one for places. The pronunciations the older cards add are left off, as on the
factory's own MY15 and MY17 cards (docs/47_guidance_and_places.md)."""
import re
import struct

from . import osm_names, street_names

MOST_NAMES = 5                      # roads or places on one sign; the factory has more than 5 on 1 in 300
SIGN = 1                            # attrID
ROADS, PLACES = 1, 4                # signType
EXIT_NUMBER = re.compile(r"[A-Z]{0,2}\d{1,3}[A-Z]{0,2}", re.ASCII)
_HEADER = struct.Struct("<BH8s")


def exit_number(ref):
    """"W5" or "82A", or "" for a ref that is no exit number: OSM has names of interchanges there too."""
    ref = (ref or "").strip().upper()
    return ref if EXIT_NUMBER.fullmatch(ref) else ""


def _names(text):
    return [osm_names.normalise(name.replace("/", " ")) for name in (text or "").split(";")]


def _first_ones(names, leave_out=()):
    return tuple(dict.fromkeys(name for name in names if name and name not in leave_out))[:MOST_NAMES]


def wording(tags):
    """(roads, places, exit number) of the sign into this road, or None."""
    roads = _first_ones(street_names.route_numbers(tags.get("destination:ref")) + _names(tags.get("destination:street")))
    places = _first_ones(_names(tags.get("destination")), leave_out=roads)
    return (roads, places, exit_number(tags.get("junction:ref"))) if roads or places else None


def place(g, si_records, signed, links, exits, stats):
    """Fills g.seg_signs, {road piece: (direction, exit number, roads, places)}: 0 for a sign read when
    driving from the piece's a end, 1 from its b end.
    signed: {one-way road piece: its wording}. exits: {junction: exit number, as OSM has it}."""
    def open_ways(s):
        return si_records[g.seg_info[s]] >> 8 & 3

    def start_of(s):
        return g.seg_a[s] if open_ways(s) == 1 else g.seg_b[s]

    def arrives(s, n):
        return open_ways(s) & (2 if g.seg_a[s] == n else 1)

    def leaves(s, n):
        return open_ways(s) & (1 if g.seg_a[s] == n else 2)

    def fork_into(s):
        """The piece leaving the fork that leads here and nowhere else, or None."""
        seen = set()
        while open_ways(s) in (1, 2) and s not in seen:
            seen.add(s)
            n = start_of(s)
            others = [t for t in g.node_arms[n] if t != s]
            if len(others) == 1:
                s = others[0]
                if s in signed or not arrives(s, n):
                    return None
                continue
            return s if any(arrives(t, n) and leaves(u, n) for t in others for u in others if t != u) else None
        return None

    g.seg_signs = {}
    for s, (roads, places, number) in signed.items():
        at_fork = fork_into(s)
        if at_fork is None:
            stats["signs with nothing to choose"] += 1
            continue
        if not number and at_fork in links:
            number = exit_number(exits.get(start_of(at_fork)))
        g.seg_signs[at_fork] = open_ways(at_fork) - 1, number, roads, places
    stats["signs"] = len(g.seg_signs)


def encode(sign, language):
    """The sign's records for tiler.build_parcel, without the length, road piece and kind they start with.
    language: the card's number for English names, which the factory puts before every name."""
    direction, number, roads, places = sign
    records = []
    for kind, names in ((ROADS, roads), (PLACES, places)):
        if names:
            text = "/".join(f"{language}^{name}" for name in names).encode("latin-1")
            records.append(_HEADER.pack(direction | kind << 2, len(text), number.encode()) + text + bytes(2 - len(text) % 2))
    return records
