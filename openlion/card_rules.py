"""What tests/card_check.py demands of a finished card beyond reading it back: the right set
of files, no map block bigger than the biggest one on a factory card, and roads a route can
run on: each wider level one network but for a few roads, no loose ferries, no turn bans that leave a driver no way on;
junctions whose roads can be told apart by their angles, and signs in the card's own form;
suburbs that can be told apart, and house numbers that are really on the roads."""
import array
import collections

from . import connectivity, exit_signs, main_roads, mapfile

# The biggest blocks measured on the MY12, MY13 and MY17 factory cards: (unpacked, stored) bytes.
# The builder aims well below (tiler.DEFAULT_LIMITS, osm_fea.MAX_PARCEL and MAX_ZIPPED).
FACTORY_ROAD_BLOCK = (39_265, 26_502)
FACTORY_FEATURE_BLOCK = (116_000, 57_420)

# Files a computer drops into folders it shows; they aren't part of the card.
CLUTTER = {".ds_store", "thumbs.db", "desktop.ini"}


def is_clutter(path):
    name = path.rsplit("/", 1)[-1].lower()
    return name in CLUTTER or name.startswith("._")


def file_problems(on_card, in_manifest, may_add=()):
    """Files missing from the card, and files on it that the factory card doesn't have.
    may_add: lower-case folder prefixes where new files are checked elsewhere (a voice pack's)."""
    on_card, in_manifest = set(on_card), set(in_manifest)
    missing = [p for p in in_manifest - on_card if not is_clutter(p)]
    extra = [p for p in on_card - in_manifest if not is_clutter(p) and not p.lower().startswith(tuple(may_add))]
    return [f"missing: {p}" for p in sorted(missing)] + [f"not on the factory card: {p}" for p in sorted(extra)]


def size_problems(name, blocks, limit):
    """blocks: (unpacked, stored) bytes of each block, in file order."""
    return [f"{name} block {i} is too big: {raw:,} bytes, {stored:,} stored (factory maximum {limit[0]:,}, {limit[1]:,})"
            for i, (raw, stored) in enumerate(blocks) if raw > limit[0] or stored > limit[1]]


def look_alike_problems(suburbs):
    """suburbs: (name shown, state) of each. A driver can't choose between two that look the same."""
    return [f"{count} suburbs in {state.title()} are all shown as {name}"
            for (name, state), count in sorted(collections.Counter(suburbs).items()) if count > 1]


class HouseNumbers:
    """The house numbers on the road pieces against the streets they belong to."""

    def __init__(self):
        self.on_a_piece = set()     # streets with a number on some piece
        self.one_sided = set()      # streets on a suburb border with numbers under one suburb only

    def add_piece(self, links):
        """links: (street, its name, numbers or None) of one road piece; a border street has a street
        record with the same name in each suburb."""
        by_name = collections.defaultdict(lambda: collections.defaultdict(set))
        for street, name, numbers in links:
            by_name[name][street] |= {numbers} - {None}
            if numbers is not None:
                self.on_a_piece.add(street)
        for streets in by_name.values():
            everything = set().union(*streets.values())
            self.one_sided.update(street for street, numbers in streets.items() if numbers != everything)

    def problems(self, promised, name_of):
        """promised: the streets whose record says they have house numbers."""
        return ([f"{name_of(street)} has lost its house numbers" for street in sorted(promised - self.on_a_piece)]
                + [f"{name_of(street)} has house numbers under one suburb only" for street in sorted(self.one_sided)])


# Of a wider road level, each direction by itself. The MY12 factory card has up to 4 km, version 2.0.0 had thousands.
# One long road whose signs in OpenStreetMap leave a direction unreachable shouldn't stop a card.
MOST_CUT_OFF_KM = 100


class Streets:
    """The most detailed road level, read back block by block. Junctions are told apart by their
    place, so a road stored in two blocks still joins the same two."""

    def __init__(self):
        self.number = {}        # a place as one number, half a pair's size -> its position in the arrays
        self.a, self.b, self.feet = array.array("i"), array.array("i"), array.array("i")

    def add(self, a, b, feet):
        for ends, (x, y) in ((self.a, a), (self.b, b)):
            ends.append(self.number.setdefault(x << 32 | y & 0xFFFFFFFF, len(self.number)))
        self.feet.append(feet)

    def landmasses(self, own_network_km=main_roads.OWN_NETWORK_KM):
        """(place -> its landmass, None if that is too small for main roads of its own; the landmasses
        big enough to need roads on every level)."""
        land = connectivity.pieces(len(self.number), zip(self.a, self.b))
        feet = collections.Counter()
        for a, length in zip(self.a, self.feet):
            feet[land[a]] += length
        big = {root for root, length in feet.items() if length >= own_network_km * main_roads.FEET_PER_KM}
        own = big.union(root for root, _ in feet.most_common(1))
        lands = {place: land[k] for place, k in self.number.items() if land[k] in own}
        return (lambda place: lands.get(place[0] << 32 | place[1] & 0xFFFFFFFF)), big


def level_problems(name, g, level, si_records, landmass, big):
    """(kilometres cut off, problems) of a wider road level. Cut off is what can't be driven both to
    and from its landmass's main network, each direction by itself, by a car that obeys one-way streets and turn bans. A level's
    file also holds the lesser roads that meet its own; those don't count."""
    records = [mapfile.seginfo_fields(v) for v in si_records]
    ways = bytearray(records[i]["drivable_lower"] | records[i]["drivable_upper"] << 1 if records[i]["rank"] >= level else 0
                     for i in g.seg_info)
    part, _ = connectivity.round_trips(*connectivity.leading_on(2 * g.n_segs, *main_roads.legal_moves(g, ways)))
    feet = collections.defaultdict(collections.Counter)         # landmass -> {network: its length}
    for drive in range(2 * g.n_segs):
        s = drive >> 1
        if ways[s] >> (drive & 1) & 1 and records[g.seg_info[s]]["class"] != main_roads.FERRY_CLASS:
            feet[landmass(g.node_xy[g.seg_a[s]])][part[drive]] += g.seg_len[s]
    cut_off = sum(sum(networks.values()) - (max(networks.values()) if land is not None else 0)
                  for land, networks in feet.items()) / main_roads.FEET_PER_KM
    problems = [f"{name}: {cut_off:,.0f} km cut off from the main network"] if cut_off > MOST_CUT_OFF_KM else []
    return cut_off, problems + [f"{name}: a landmass without roads"] * len(big - feet.keys())


def loose_ferry(classes):
    """Is a ferry the only road at a junction? classes: those of the roads there."""
    return list(classes) == [main_roads.FERRY_CLASS]


def closed_in(exits, banned):
    """Is every way out of a junction banned? exits: whether a car can drive out on each arm, the
    one it came on included; banned: its road's mask of forbidden exits."""
    return any(exits) and banned & (1 << len(exits)) - 1 == (1 << len(exits)) - 1


def at_one_angle(here, first_points):
    """Do two of a junction's roads leave it in exactly the same direction, or in none? first_points: where each heads for."""
    ways = [(x - here[0], y - here[1]) for x, y in first_points]
    return len(ways) > 1 and (0, 0) in ways or any(dx * ey == dy * ex and dx * ex + dy * ey > 0 for k, (dx, dy) in enumerate(ways) for ex, ey in ways[:k])


def sound_sign(sign, road, english):
    """sign: from mapfile.signposts(). It has to be on a road open in the direction it is read in, and say
    something, each name marked as English by the card's own number."""
    is_open = road["drivable_upper" if sign["signLevel"] else "drivable_lower"]
    return bool(sign["attrID"] == exit_signs.SIGN and sign["signType"] in (exit_signs.ROADS, exit_signs.PLACES) and is_open
                and all(sign["text"]) and all(name.startswith(f"{english}^") for name in sign["raw_msg"].split("/")))
