"""Check a VY/VZ map disc's image before anything is built from it. Reads only.

  python -m openlion.carin_disc IMAGE [--save COPY.iso] [--json]

IMAGE is an ISO, or a BIN, IMG, CUE or CCD file (carin_image). It can be used if it is one of VDO's discs that the
builder knows and the image is, bit for bit, what that disc has. Nothing less finds every scratch: over half of the 2004
map has no check of its own, and VDO's signature covers only a few of its blocks. --save writes the image as
a plain ISO, once it has passed; it never writes over a file.

With --json, the last line printed is one JSON object:
  {"event": "result", "ok": true, "name": ..., "disc_id": n, "map_release": n, "software_release": n,
   "sha256": of the plain ISO, "bytes": n}
  {"event": "result", "ok": false, "reason": "not_a_map_disc" / "unknown_year" / "ours" / "damaged" / "failed",
   "error": for the owner to read, "detail": for a report, and disc_id etc. when the disc says them}
The detail of a damaged disc says whether the signature fits. If it does, it can be a disc OpenLion made before it marked
them, or another version by VDO: we know of none, but the same detail from more than one owner would show it.
No map content is in either, so both are safe to attach to a public report.
"""
import argparse
import dataclasses
import errno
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
KNOWN_DISCS = {                 # {disc number: fingerprint}
    11175: "22c2da0002603b01ecdd308ba11ca63e92908e3db9ee47872d44774ad345b2ec",
    15210: "4155d50e08827e2b522f4c23d3fe1a05c51cf441c1ed5227e5b12bdf51c81bc4",
    19408: "34cd971b725c224e330d6b0060d3f3af2990fbbcb00558330f7f995fc4b27e7c",
    21373: "24b7b320ceeacdf93612506b2f581faa78989a2c523c7ad21ed56b4249f4a6e8",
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

    @property
    def sha256(self):
        return sha256(self.img)


def sha256(content):
    return hashlib.sha256(content).hexdigest()


def fingerprint(img):
    """SHA-256 of a disc up to the end of its last file. How much blank follows depends on the drive that copied it."""
    return sha256(memoryview(img)[:max(f.lba * carin.SECTOR + f.size for f in carin.iso_files(img))])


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
    return NotUsable(DAMAGED, "This isn't an exact copy of the original VDO disc. Clean the original and copy it again.", f"{type(why).__name__}: {why}")


def _look_inside(img):
    if MAP_FILE not in {f.path for f in carin.iso_files(img)}:
        raise NotUsable(NOT_A_MAP_DISC, "This isn't a VY/VZ map disc.", "no carindb")
    edition = carin.edition(img)
    if MAP_RELEASES.get(edition.disc_id) != edition.map_release:
        raise NotUsable(UNKNOWN_YEAR, f"OpenLion can't use this map disc yet (disc number {edition.disc_id}).", edition=edition)
    db = carin.read_db(img)[1]
    if carin_poi.is_ours(db):
        raise NotUsable(OURS, "OpenLion made this disc. Use the original VDO disc instead.", edition=edition)
    if fingerprint(img) != KNOWN_DISCS[edition.disc_id]:
        fits = carin_signature.fits(img, carin_signature.PUBLIC_KEY)
        raise DamagedTable(f"not the disc we know as {edition.disc_id}. The signature {'fits' if fits else 'does not fit'}")
    return Disc(img, edition)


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
        said = {"ok": True, **_about(disc.edition), "sha256": disc.sha256, "bytes": len(disc.img)}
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
