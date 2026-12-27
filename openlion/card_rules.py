"""What tests/card_check.py demands of a finished card beyond reading it back: the right set
of files, and no map block bigger than the biggest one on a factory card."""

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
