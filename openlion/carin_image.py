"""Read a map disc's image, whatever program made it, as a plain ISO.

A CD's sectors are 2,352 bytes, of which 2,048 are the file system. An ISO has only those. BIN and IMG files often have
whole sectors, with a CUE or CCD file beside them that says so. What a file holds is told by its content, not by its name.
Whole sectors carry their own address and checksum, so a sector the drive couldn't read shows up here.
"""
import os
import re
import struct

from .common import DamagedTable

SECTOR, RAW_SECTOR = 2048, 2352
MOST_BYTES = 1 << 30            # the longest CD is 0.9 GB, in whole sectors
START_MARK = b"\0" + b"\xff" * 10 + b"\0"
LEAD_IN = 150                   # sector 0 has the address 00:02:00
VOLUME, VOLUME_MARK, VOLUME_SIZE = 16 * SECTOR, b"CD001", 80
# {mode: (where the data starts, where what the checksum covers starts, where the checksum is)}
LAYOUTS = {1: (16, 0, 2064), 2: (24, 16, 2072)}
SECOND_FORM = 0x20              # flag of a mode 2 sector without a checksum we can hold it to: video and sound


class NotAnImage(ValueError):
    """The chosen file isn't a disc image OpenLion can read."""


def read(path):
    """The image's plain ISO. path: an ISO, BIN or IMG file, or the CUE or CCD file that goes with one."""
    image = _image_beside(path)
    if os.path.getsize(image) > MOST_BYTES:
        raise NotAnImage("this file is too big to be a CD's image")
    with open(image, "rb") as f:
        img = f.read()
    if img.startswith(START_MARK):
        img = _plain(img)
    if img[VOLUME + 1:VOLUME + 6] != VOLUME_MARK:
        raise NotAnImage("this file isn't a disc image OpenLion can read")
    if len(img) < struct.unpack_from("<I", img, VOLUME + VOLUME_SIZE)[0] * SECTOR:
        raise DamagedTable("the image is cut short")
    return img


def _image_beside(path):
    """The file with the sectors: the one a CUE sheet names, the IMG beside a CCD, or path itself."""
    folder, name = os.path.split(path)
    stem, kind = os.path.splitext(name)
    if kind.lower() == ".ccd":
        wanted = stem + ".img"
    elif kind.lower() == ".cue":
        wanted = _named_in(path)
    else:
        return path
    here = {n.lower(): n for n in os.listdir(folder or ".")}
    if wanted.lower() not in here:
        raise NotAnImage(f"the image that goes with {name} isn't in the same folder")
    return os.path.join(folder, here[wanted.lower()])


def _named_in(cue):
    with open(cue, "rb") as f:
        sheet = f.read()
    try:
        text = sheet.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = sheet.decode("cp1252", "replace")
    found = re.search(r'^\s*FILE\s+(?:"([^"]+)"|(\S+))', text, re.IGNORECASE | re.MULTILINE)
    if not found:
        raise NotAnImage(f"{os.path.basename(cue)} doesn't name an image")
    return re.split(r"[\\/]", found[1] or found[2])[-1]


def _plain(img):
    """The 2,048 bytes of data of every whole sector."""
    if len(img) % RAW_SECTOR:
        raise DamagedTable("the image is cut short")
    out = bytearray()
    for number in range(len(img) // RAW_SECTOR):
        sector = img[number * RAW_SECTOR:(number + 1) * RAW_SECTOR]
        mode = sector[15]
        if sector[:12] != START_MARK or _address(sector) != number or mode not in LAYOUTS:
            raise DamagedTable(f"sector {number} of the image is damaged")
        data, covered, checksum = LAYOUTS[mode]
        second_form = mode == 2 and sector[18] & SECOND_FORM
        if not second_form and _checksum(sector[covered:checksum]) != struct.unpack_from("<I", sector, checksum)[0]:
            raise DamagedTable(f"sector {number} of the image is damaged")
        out += sector[data:data + SECTOR]
    return bytes(out)


def _address(sector):
    minutes, seconds, frames = ((b >> 4) * 10 + (b & 15) for b in sector[12:15])
    return (minutes * 60 + seconds) * 75 + frames - LEAD_IN


def _checksum_steps():
    """What two bytes at a time do to a CD sector's checksum."""
    single = []
    for value in range(256):
        for _ in range(8):
            value = value >> 1 ^ (0xD8018001 if value & 1 else 0)
        single.append(value)
    pairs = []
    for value in range(1 << 16):
        value = value >> 8 ^ single[value & 0xFF]
        pairs.append(value >> 8 ^ single[value & 0xFF])
    return pairs


STEPS = _checksum_steps()


def _checksum(data):
    total = 0
    for pair in struct.unpack(f"<{len(data) // 2}H", data):
        total ^= pair
        total = total >> 16 ^ STEPS[total & 0xFFFF]
    return total
