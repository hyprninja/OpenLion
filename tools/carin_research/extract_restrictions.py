"""Banned turns for cars from an OSM extract, for carin_build --restrictions.

  python tools/carin_research/extract_restrictions.py EXTRACT.osm.pbf restrictions.pickle

Writes [(only, from way, via, to way)]: only is True for "only this way" signs, via is a
node id or a tuple of way ids. Bans that hold at certain hours only are left out: the disc
has no field for hours, so a turn is either always banned or never.
"""
import itertools
import pickle
import sys

from extract_ferries import RELATION, blocks, packed, running, strings, tagged

CARS = {"motorcar", "motor_vehicle", "vehicle"}
HOURS = ("hour_on", "hour_off", "day_on", "day_off", "restriction_hours", "opening_hours")
NODE, WAY_MEMBER = 0, 1             # member types


def rule(tags):
    """True: only this way; False: not this way; None: not a ban on cars at all hours."""
    kind = tags.get("restriction", "")
    if tags.get("type") != "restriction" or not kind.startswith(("no_", "only_")):
        return None
    if CARS & set(tags.get("except", "").replace(",", ";").replace(" ", "").split(";")):
        return None
    if "@" in kind or any(key in tags for key in HOURS):       # "no_right_turn @ (07:00-09:00)"
        return None
    return kind.startswith("only_")


def restrictions(block):
    words = strings(block)
    for relation, tags in tagged(block, {RELATION}):
        only = rule(tags)
        if only is None:
            continue
        roles = [words[i] for i in packed(relation.get(8, b""))]
        members = list(zip(roles, running(packed(relation.get(9, b""))), packed(relation.get(10, b""))))
        ways = lambda role: [i for r, i, kind in members if r == role and kind == WAY_MEMBER]
        nodes = [i for r, i, kind in members if r == "via" and kind == NODE]
        via = nodes[0] if len(nodes) == 1 else tuple(ways("via"))
        if via:
            for came, to in itertools.product(ways("from"), ways("to")):
                yield only, came, via, to


def main(extract, out):
    found = [r for block in blocks(extract) if b"restriction" in block for r in restrictions(block)]
    with open(out, "wb") as f:
        pickle.dump(found, f)
    print(f"{len(found):,} banned turns, {sum(r[0] for r in found):,} of them 'only this way', "
          f"{sum(isinstance(r[2], tuple) for r in found):,} across other roads")


if __name__ == "__main__":
    main(*sys.argv[1:])
