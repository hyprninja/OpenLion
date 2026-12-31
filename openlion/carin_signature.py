"""Check a VY/VZ map disc's signature the way the PC5400 does (doc 43).

The disc's DAYTON2 file, or DAYTON on the 2004 disc, is an ECDSA signature on the published curve secp160r2, over a SHA-1 hash of
the start-up and licensing blocks and a few files. PUBLIC_KEY is the unit's own key for it. It can only check a signature,
not make one.
"""
import hashlib
import struct

from . import carin
from .carin_country import EDITION
from .common import DamagedTable

PUBLIC_KEY = bytes.fromhex("8c849a15a63da400bf0d134e91197c343653549e3a5a5184c31bc466ef07988e8ac758bd4015eada")
PRIME = 0xFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFEFFFFAC73
A, B = PRIME - 3, 0xB4E134D3FB59EB8BAB57274904664D5AF50388BA
ORDER = 0x0100000000000000000000351EE786A818F3A1A16B
BASE = (0x52DCB034293A117E1F4FF11B30F7199D3144CE6D, 0xFEAFFEF2E331F296E071FA0DF9982CFEA7D43F2E)
HALF = 21                       # bytes of each of a signature's two numbers

NEWER = 0x2C                    # the table that makes the unit check DAYTON2
SIGNED_IN_ORDER = (0x12, 0x13, 0x07, 0x0B, 0x0A, 0x24, 0x27, 0x2A, NEWER)      # then the edition block


def fits(img, key=PUBLIC_KEY):
    """Whether the disc's signature fits what it covers. Raises DamagedTable where a part of it is missing."""
    signature = _file(img, "DAYTON2" if NEWER in {u.table for u in carin.units(carin.read_db(img)[1])} else "DAYTON")
    return _valid(hashlib.sha1(signed_message(img)).digest(), signature, key)


def signed_message(img):
    db = carin.read_db(img)[1]
    units = carin.units(db)
    first_of = {}
    for u in units:
        first_of.setdefault(u.table, u)
    if 0x12 not in first_of:
        raise DamagedTable("the map has no first block")
    edition = struct.unpack_from(">I", carin.decode(db, first_of[0x12]), EDITION)[0] >> 8 << 8
    blocks = [first_of[t] for t in SIGNED_IN_ORDER if t in first_of] + [u for u in units if u.off == edition]
    return b"".join([*(_without_codec(db, u) for u in blocks), _file(img, "BIBLIOGR"), *map(_flipped, _licence_files(img))])


def _without_codec(db, unit):
    """A block as the unit hashes it: unpacked, its codec as nought, and no longer than its own page count."""
    block = bytearray(carin.decode(db, unit))
    block[6:8] = bytes(2)
    return bytes(block[:db[unit.off + 3] * carin.PAGE])


def _licence_files(img):
    by_name = {f.path.rsplit("/", 1)[-1]: f for f in carin.iso_files(img)}
    listed = ["META_DATA.CPR"] if "META_DATA.CPR" in by_name else \
        [f.path for f in sorted(carin.iso_files(img), key=lambda f: f.path) if f.path.endswith(".PSC")]
    return [_file(img, name) for name in ("TPD3.DIC", *listed)]


def _flipped(content):
    return bytes(byte ^ 0xFF or 0x30 for byte in content)


def _file(img, name):
    found = next((f for f in carin.iso_files(img) if f.path == name or f.path.rsplit("/", 1)[-1] == name), None)
    if found is None:
        raise DamagedTable(f"no {name} on this disc")
    start = found.lba * carin.SECTOR
    return img[start:start + found.size]


# ---- the curve ---------------------------------------------------------------

def point(key):
    return int.from_bytes(key[:20], "big"), int.from_bytes(key[20:], "big")


def plus(p, q):
    """The sum of two points; None is the curve's nought."""
    if p is None or q is None:
        return q or p
    if p[0] != q[0]:
        slope = (q[1] - p[1]) * pow(q[0] - p[0], -1, PRIME)
    elif (p[1] + q[1]) % PRIME:
        slope = (3 * p[0] * p[0] + A) * pow(2 * p[1], -1, PRIME)
    else:
        return None
    x = (slope * slope - p[0] - q[0]) % PRIME
    return x, (slope * (p[0] - x) - p[1]) % PRIME


def times(k, p):
    total = None
    while k:
        if k & 1:
            total = plus(total, p)
        p = plus(p, p)
        k >>= 1
    return total


def _valid(digest, signature, key):
    r, s = int.from_bytes(signature[:HALF], "big"), int.from_bytes(signature[HALF:], "big")
    if not (0 < r < ORDER and 0 < s < ORDER):
        return False
    inverse = pow(s, -1, ORDER)
    where = plus(times(int.from_bytes(digest, "big") * inverse % ORDER, BASE), times(r * inverse % ORDER, point(key)))
    return where is not None and where[0] % ORDER == r
