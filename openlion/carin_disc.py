"""Check a VY/VZ map disc's image before anything is built from it. Reads only.

  python -m openlion.carin_disc IMAGE [--save COPY.iso] [--json]

IMAGE is an ISO, or a BIN, IMG, CUE or CCD file (carin_image). It can be used if it is one of VDO's discs that the
builder knows, OpenLion didn't make it, every block that is packed unpacks, and VDO's signature fits. --save writes the
image as a plain ISO, once it has passed; it never writes over a file.

With --json, the last line printed is one JSON object:
  {"event": "result", "ok": true, "name": ..., "disc_id": n, "map_release": n, "software_release": n,
   "known_copy": bool, "sha256": of the plain ISO, "bytes": n}
  {"event": "result", "ok": false, "reason": "not_a_map_disc" / "unknown_year" / "ours" / "damaged" / "failed",
   "error": for the owner to read, "detail": for a report, and disc_id etc. when the disc says them}
known_copy: whether the map is, bit for bit, the one we know that disc to have. If not, all the checks passed even so:
it may be another pressing, or damaged in a block of VDO's own packing, which nothing here can unpack.
No map content is in either, so both are safe to attach to a public report.
"""
import argparse
import dataclasses
import hashlib
import json
import os
import struct
import sys

if not __package__:
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from openlion import carin, carin_image, carin_poi, carin_signature  # noqa: E402
from openlion.common import DamagedTable  # noqa: E402

NOT_A_MAP_DISC, UNKNOWN_YEAR, OURS, DAMAGED = "not_a_map_disc", "unknown_year", "ours", "damaged"
MAP_FILE = "/" + carin.DB_NAME.decode()
# {disc number: SHA-256 of its unpacked map}
KNOWN_MAPS = {
    11175: "d9c5d9281644e1dd03d542471f0080578529f4f9c52b1ffdb3c44a33b6c952a3",
    15210: "a6ac0e4e561b5ccf93f2275a5996f38ec54355004a846370bb9c2c321fd5b97d",
    19408: "b5a974ea21ba171cb54de20a8f2e5f8362ff9782849b926d8be8641df26cf10b",
    21373: "5fc611d4cc21a363d1e2bfef3a033ce457d85b00a0325ea4661887f285139b9b",
}
MAP_RELEASES = {11175: 27, 15210: 32, 19408: 34, 21373: 34}     # {disc number: layout of its map}
UNREADABLE = (ValueError, IndexError, struct.error, RecursionError)     # what a scrambled file makes of reading it


class NotUsable(Exception):
    """The image can't be built from. str() is for the owner; detail is for a report."""

    def __init__(self, reason, message, detail="", edition=None):
        super().__init__(message)
        self.reason, self.detail, self.edition = reason, detail, edition


@dataclasses.dataclass(frozen=True)
class Disc:
    img: bytes                  # as a plain ISO
    edition: carin.Edition
    known_copy: bool

    @property
    def sha256(self):
        return hashlib.sha256(self.img).hexdigest()


def look(path):
    """The disc of an image that can be built from. Raises NotUsable for any other."""
    try:
        img = carin_image.read(path)
    except carin_image.NotAnImage as e:
        raise NotUsable(NOT_A_MAP_DISC, "This isn't a VY/VZ map disc.", str(e)) from e
    except DamagedTable as e:
        raise _damaged(e) from e
    try:
        return _look_inside(img)
    except UNREADABLE as e:
        raise _damaged(e) from e


def _damaged(why):
    return NotUsable(DAMAGED, "This copy of the disc is damaged. Clean the disc and copy it again.", f"{type(why).__name__}: {why}")


def _look_inside(img):
    if MAP_FILE not in {f.path for f in carin.iso_files(img)}:
        raise NotUsable(NOT_A_MAP_DISC, "This isn't a VY/VZ map disc.", "no carindb")
    edition = carin.edition(img)
    if MAP_RELEASES.get(edition.disc_id) != edition.map_release:
        raise NotUsable(UNKNOWN_YEAR, f"OpenLion can't use this map disc yet (disc number {edition.disc_id}).", edition=edition)
    db = carin.read_db(img)[1]
    if carin_poi.is_ours(db):
        raise NotUsable(OURS, "OpenLion made this disc. Use the original VDO disc instead.", edition=edition)
    for unit in carin.units(db):
        if unit.codec != carin.CODEC_E:
            carin.decode(db, unit)
    if not carin_signature.fits(img, carin_signature.PUBLIC_KEY):
        raise DamagedTable("the signature doesn't fit")
    return Disc(img, edition, hashlib.sha256(db).hexdigest() == KNOWN_MAPS[edition.disc_id])


def save_new(path, content):
    """Write a file under a temporary name first, so that path is only ever a whole one. Never over another file."""
    if os.path.exists(path):
        raise FileExistsError(f"{os.path.basename(path)} already exists")
    partial = path + ".partial"
    try:
        with open(partial, "wb") as f:
            f.write(content)
        os.rename(partial, path)
    finally:
        if os.path.exists(partial):
            os.remove(partial)


def why_not(e):
    """What to say of a file that couldn't be read or written, without its folder: that may hold the owner's name."""
    return e.strerror or str(e) if isinstance(e, OSError) else str(e)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("image")
    ap.add_argument("--save", metavar="COPY.iso", help="save the image as a plain ISO, if it passes")
    ap.add_argument("--json", action="store_true", help="print the result as a JSON object")
    a = ap.parse_args(argv)
    try:
        disc = look(a.image)
        if a.save:
            save_new(a.save, disc.img)
        said = {"ok": True, **_about(disc.edition), "known_copy": disc.known_copy, "sha256": disc.sha256, "bytes": len(disc.img)}
    except NotUsable as e:
        said = {"ok": False, "reason": e.reason, "error": str(e), "detail": e.detail, **(_about(e.edition) if e.edition else {})}
    except OSError as e:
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
