"""Check a VY/VZ map disc's image before anything is built from it. Reads only.

  python -m openlion.carin_disc IMAGE [--save COPY.iso] [--json]

IMAGE is an ISO, or a BIN, IMG, CUE or CCD file (carin_image). --save writes it as a plain ISO, once it has passed; it
never writes over a file.

A disc we know passes if it is, bit for bit, what we know it to be. VDO put out a new version every six months or so, and
we have seen four, so any other disc passes with a warning if the builder can follow it: VDO's signature fits, the records
it lists have the sizes the builder is written for, its index, lists and streets lead where they should, and the part of
the map that a build replaces holds nothing the builder doesn't make.

With --json, the last line printed is one JSON object:
  {"event": "result", "ok": true, "name": ..., "disc_id": n, "map_release": n, "software_release": n,
   "year": of its map, "warning": for the owner to read, or null, "sha256": of the plain ISO, "bytes": n}
  {"event": "result", "ok": false, "reason": "not_a_map_disc" / "unknown_layout" / "ours" / "damaged" / "failed",
   "error": for the owner to read, "detail": for a report, and disc_id etc. when the disc says them}
No map content is in either, so both are safe to attach to a public report.
"""
import argparse
import dataclasses
import errno
import hashlib
import json
import math
import os
import struct
import sys

if not __package__:
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from openlion import carin, carin_build, carin_check, carin_country, carin_image, carin_kept, carin_layout, carin_poi  # noqa: E402
from openlion import carin_signature  # noqa: E402
from openlion.common import DamagedTable  # noqa: E402

NOT_A_MAP_DISC, UNKNOWN_LAYOUT, OURS, DAMAGED = "not_a_map_disc", "unknown_layout", "ours", "damaged"
MAP_FILE = "/" + carin.DB_NAME.decode()
KNOWN_DISCS = {                 # {disc number: fingerprint}
    11175: "22c2da0002603b01ecdd308ba11ca63e92908e3db9ee47872d44774ad345b2ec",
    15210: "4155d50e08827e2b522f4c23d3fe1a05c51cf441c1ed5227e5b12bdf51c81bc4",
    19408: "34cd971b725c224e330d6b0060d3f3af2990fbbcb00558330f7f995fc4b27e7c",
    21373: "24b7b320ceeacdf93612506b2f581faa78989a2c523c7ad21ed56b4249f4a6e8",
}
OURS_WITHOUT_THE_MARK = {       # those of our discs from before OpenLion HQ that have a signature that fits
    "7c47fbeb0927e4bdb6e1e4aa6460453623dacf7388924ec6fa5df6a9fa05a73f",
    "b69ad38f35fc7c77fe2802085b4e1474ef257bd1f3263944dd476e536bb17381",
    "0fd1647dd37111e03b96f6e11e07766a9d213f78a0da4c21a7d4053f777f871f",
    "96e358185e79dde3008b949745f608e557ce0d873b91e06e2fd85f5c6e41bde5",
    "3d6a899b4fe97d27337bc5679d5452c8b42a33eed7cac69dc1e558956142fe79",
    "7a722ce97ac799ea119ae5391affae81727b74d7115bed60b217ac64d9e6deeb",
    "91eb552bd7405b1f0ad0e4b68ccf62b8182a28ef4efd4e836c2d423d6c26b467",
}
MOST_FAULTS = 10                # VDO's own maps have one at most (carin_check); one scratch can make over a hundred
CAN_BE_BLANK = {0x05, 0x08, 0x16}   # tables with whole blank sectors on VDO's own discs
REPLACED = {0x05, 0x08, 0x09, *(table for table in carin_build.DISC_ORDER if isinstance(table, int))}   # 0x05 is only filler
NEW_VERSION = ("OpenLion hasn't seen this version of the disc before. VDO's signature and the layout check out, so it should "
               "work, but nobody has tried it. Not every part of a disc can be checked for scratches, so if yours is marked, "
               "clean it and copy it again first. To have it fully checked for the next version of OpenLion, please raise an "
               "issue at https://github.com/hyprninja/OpenLion/issues and offer a copy of your disc. We'll arrange there how to send it.")
# what a scrambled file makes of reading it
UNREADABLE = (ValueError, LookupError, ArithmeticError, TypeError, struct.error, RecursionError)


class NotUsable(Exception):
    """The image can't be built from. str() is for the owner; detail is for a report."""

    def __init__(self, reason, message, detail="", edition=None):
        super().__init__(message)
        self.reason, self.detail, self.edition = reason, detail, edition


@dataclasses.dataclass(frozen=True)
class Disc:
    img: bytes                  # as a plain ISO
    edition: carin.Edition
    warning: str = None         # for the owner

    @property
    def sha256(self):
        return sha256(self.img)


def sha256(content):
    return hashlib.sha256(content).hexdigest()


def fingerprint(img):
    """SHA-256 of a disc up to the end of its last file. How much blank follows depends on the drive that copied it."""
    return sha256(memoryview(img)[:max(f.lba * carin.SECTOR + f.size for f in carin.iso_files(img))])


def year(img):
    """The year a disc's map was made: that of its file, which a directory gives as the years since 1900."""
    return 1900 + img[next(f.record for f in carin.iso_files(img) if f.path == MAP_FILE) + 18]


def look(path):
    """The disc of an image that can be built from. Raises NotUsable for any other."""
    try:
        img = carin_image.read(path)
    except carin_image.NotAnImage as e:
        raise NotUsable(NOT_A_MAP_DISC, "This isn't a VDO Maps disc for the VY or VZ Commodore.", str(e)) from e
    except UNREADABLE as e:
        raise _damaged(e) from e
    try:
        return _look_inside(img)
    except UNREADABLE as e:
        raise _damaged(e) from e


def _damaged(why, edition=None):
    return NotUsable(DAMAGED, "This copy of the disc is damaged. Clean the original and copy it again. If that doesn't help, "
                     "please report it.", f"{type(why).__name__}: {why}", edition)


def _look_inside(img):
    if MAP_FILE not in {f.path for f in carin.iso_files(img)}:
        raise NotUsable(NOT_A_MAP_DISC, "This isn't a VDO Maps disc for the VY or VZ Commodore.", "no carindb")
    edition = carin.edition(img)
    known = fingerprint(img)
    if known == KNOWN_DISCS.get(edition.disc_id):
        return Disc(img, edition)
    try:
        map_file, db = carin.read_db(img)
        if known in OURS_WITHOUT_THE_MARK or carin_poi.is_ours(db):
            raise NotUsable(OURS, "OpenLion made this disc. Use the original VDO disc instead.", edition=edition)
        if not carin_signature.fits(img, carin_signature.PUBLIC_KEY):
            raise DamagedTable("the signature doesn't fit")
        has_checksums = map_file.size != len(db)            # each piece of a packed map has one, and they were right
        _check_for_scratches(db, has_checksums)             # first, so that a scratch isn't taken for a new layout
        try:
            kept = _follow(db)
        except (*UNREADABLE, RuntimeError, StopIteration) as e:
            if edition.disc_id in KNOWN_DISCS:
                raise                                       # we can follow that one, so it's this copy
            raise NotUsable(UNKNOWN_LAYOUT, f"OpenLion can't use this version of the map disc yet (disc number {edition.disc_id}). "
                            "If your disc is marked, clean it and copy it again. If not, please report it.",
                            f"{type(e).__name__}: {e}", edition) from e
        faults = carin_check.problems(db)
        if sum(faults.values()) > MOST_FAULTS or carin_check.problems(db, db, kept):    # none may be left in the new map
            raise DamagedTable(f"the map has faults: {dict(faults)}")
    except (*UNREADABLE, RuntimeError, StopIteration) as e:
        raise _damaged(e, edition) from e
    return Disc(img, edition, NEW_VERSION)


def _follow(db):
    """Find in a signed map all that the builder needs. -> the addresses of the blocks that a new map keeps.
    Raises for a map the builder isn't written for."""
    sizes = carin_layout.surprises(carin.decode(db, next(u for u in carin.units(db) if u.table == 0x12)))
    if sizes:
        raise ValueError("sizes of records: " + ", ".join(f"{kind:#x} {size}" for kind, size in sizes))
    factory = carin_build.Factory(db)
    layout = factory.layout
    if layout.suburbs_listed and (layout.header < 48 or layout.place_size < 24 or layout.street_size < 6):
        raise ValueError("places list the suburbs of their streets, and there is no room for it")
    carin_country.check_lists(factory.demands, factory)
    _check_kinds_of_place(factory.layout.kinds, [kind for kind, _where in factory.demands.lists])
    for layer in carin_kept.MAP_LAYERS:
        _check_grid(factory, layer)
    kept = carin_kept.Kept.of(factory).units
    replaced = range(factory.layout.start, factory.background_start())
    lost = {unit.table for unit in factory.units if unit.off in replaced} - REPLACED
    if lost:
        raise ValueError("blocks a new map would leave out: " + ", ".join(f"table {table:#x}" for table in sorted(lost)))
    return {unit.off for unit in factory.units if unit.off not in replaced or unit.off in kept}


def _check_kinds_of_place(on_disc, nationwide):
    """The builder puts each place under its own kind or a stand-in, and fills the country's lists from those."""
    ours = {kind if kind in on_disc else carin_poi.STAND_IN.get(kind) for kind in carin_poi.CATEGORY.values()}
    listed = {carin_poi.CHOSEN_FROM.get(kind, (kind,))[0] for kind in nationwide}
    if not nationwide or not ours <= on_disc or not listed <= ours:
        raise ValueError(f"kinds of place: {sorted(on_disc)}, nationwide {sorted(nationwide)}")


def _check_grid(factory, layer):
    """The builder makes each grid as many blocks long as this, and puts them where the disc has its own."""
    size, squares, blocks = factory.grid_cached(layer)
    across = factory.layout.world[2] // size
    needed = math.ceil(across ** 2 / carin_build.GridUnit.per_unit(factory.grid_pages(layer)))
    if (len(squares), len(blocks)) != (across ** 2, needed):
        raise ValueError(f"map layer {layer}: {len(squares)} squares of {size:#x} in {len(blocks)} blocks")


def _check_for_scratches(db, has_checksums):
    for unit in carin.units(db):
        if unit.codec == carin.ZLIB:
            carin.decode(db, unit)
        if not has_checksums and unit.table not in CAN_BE_BLANK:
            for at in range(-(-unit.off // carin.SECTOR) * carin.SECTOR, unit.off + unit.size - carin.SECTOR + 1, carin.SECTOR):
                if not any(db[at:at + carin.SECTOR]):
                    raise DamagedTable(f"nothing at {at:#x}, in a block of table {unit.table:#x}")


def clear_the_way(path, source):
    """Before making path from the image source: refuse a name that can't be used, and remove what a crash left."""
    partial = path + ".partial"
    if os.path.exists(path):
        raise FileExistsError(f"{os.path.basename(path)} already exists. Choose another name.")
    if os.path.exists(partial):
        if os.path.samefile(partial, source):
            raise FileExistsError(f"{os.path.basename(path)} is too like the name of the factory disc's image. Choose another name.")
        os.remove(partial)


def save_new(path, content):
    """Write a file under a temporary name and read it back, so that path is only ever a whole one. Never over another file."""
    if os.path.exists(path):
        raise FileExistsError(f"{os.path.basename(path)} already exists. Choose another name.")
    partial = path + ".partial"
    try:
        with open(partial, "wb") as f:
            f.write(content)
            f.flush()
            os.fsync(f.fileno())        # a power cut can't leave the final name on half a file
        if _read_back(partial) != content:
            raise OSError(f"{os.path.basename(path)} isn't the same when it's read back. The disk may be failing.")
        os.rename(partial, path)
    finally:
        if os.path.exists(partial):
            os.remove(partial)


def _read_back(path):
    with open(path, "rb") as f:
        return f.read()


def why_not(e):
    """What to tell the owner. A file is named without its folder: that may hold the owner's name."""
    if isinstance(e, MemoryError):
        return "The computer ran out of memory. Close other programs and try again."
    if not isinstance(e, OSError):
        return "Something went wrong in OpenLion. Please report this."
    if not e.strerror:
        return str(e)
    if e.errno == errno.ENOSPC:
        return "The disk is full. Free some space and try again."
    name = f" ({os.path.basename(str(e.filename))})" if e.filename else ""
    if isinstance(e, FileNotFoundError):
        return f"A file or folder isn't there any more{name}. Check the disk and choose it again."
    return f"A file couldn't be read or written{name}: {e.strerror}. Check the disk and try again."


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("image")
    ap.add_argument("--save", metavar="COPY.iso", help="save the image as a plain ISO, if it passes")
    ap.add_argument("--json", action="store_true", help="print the result as a JSON object")
    a = ap.parse_args(argv)
    try:
        disc = look(a.image)
        if a.save:
            clear_the_way(a.save, a.image)
            save_new(a.save, disc.img)
        said = {"ok": True, **_about(disc.edition), "year": year(disc.img), "warning": disc.warning, "sha256": disc.sha256, "bytes": len(disc.img)}
    except NotUsable as e:
        said = {"ok": False, "reason": e.reason, "error": str(e), "detail": e.detail, **(_about(e.edition) if e.edition else {})}
    except Exception as e:
        said = {"ok": False, "reason": "failed", "error": why_not(e), "detail": type(e).__name__}
    if a.json:
        print(json.dumps({"event": "result", **said}), flush=True)
    else:
        print("\n".join(f"{name}: {value}" for name, value in said.items()))
    return 0 if said["ok"] else 1


def _about(edition):
    return {"name": edition.name, **dataclasses.asdict(edition)}


if __name__ == "__main__":
    sys.exit(main())
