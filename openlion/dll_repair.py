"""Optional, experimental: repairs a memory leak in the MY13 card's map program (report 29).

Both copies of dbal_dll.dll on the MY13 card (8.6 and 9.3) set aside 2,000 bytes in
db_road_data_V005 before looking whether the road is already remembered. When it is, the
pointer is overwritten and that memory is never given back. The MY12, MY15 and MY17 cards'
versions don't do this.

The repair uses the space of a debug log call on that path to give the memory back first.
Size, layout and every other byte stay as they are. Only the two files known by their SHA-256
are ever changed, on the new card only, and only when the user asks for it.
"""
import collections
import hashlib
import os
import struct

Repair = collections.namedtuple("Repair", "offset factory repaired")    # file offset, SHA-256 before and after

REPAIRS = {
    "db_aunz/dbal/v008_006/dbal_dll.dll": Repair(
        0x5EC14, "e56632d3a525679ef62ae09b9d663ddfac7bdce6e88028b0294f702e210b0869",
        "27ce0db1dea6ea8c0efeb92be3254b5853614464dcdbd6b7f5186941da8d45e6"),
    "db_aunz/dbal/v009_003/dbal_dll.dll": Repair(
        0x5EADC, "ac90ad34a7905bdabb81919ef07323cb30c0a5ade6f72ef9f85eb2fc0f6da4ad",
        "692924e7120723f0db7b29cc1f48fa16a547ffe5a839e0ac05a5a7a67a4af2c2"),
}

NEW_CODE = struct.pack(
    "<15I",
    0xE59F3824,         # ldr r3, [pc, #0x824]    oslib_free_memory, as the function calls it elsewhere
    0xE1A0000B,         # mov r0, fp              the 2,000 bytes
    0xE1A0E00F,         # mov lr, pc
    0xE593F000,         # ldr pc, [r3]
    0xE5957028,         # ldr r7, [r5, #0x28]     from here as in the factory code, without its log call
    0xE5958020,         # ldr r8, [r5, #0x20]
    0xE595B024,         # ldr fp, [r5, #0x24]
    0xE58D7038,         # str r7, [sp, #0x38]
    0xE3A07001,         # mov r7, #1
    *[0xE1A00000] * 6)  # nop


class RepairError(Exception):
    """The card's map program isn't the one the repair was made for."""


def _find(folder, path):
    """path's own spelling in folder (the MY13 card's names are upper case), or None."""
    found = []
    for part in path.split("/"):
        names = os.listdir(os.path.join(folder, *found)) if os.path.isdir(os.path.join(folder, *found)) else []
        name = next((n for n in names if n.lower() == part), None)
        if name is None:
            return None
        found.append(name)
    return "/".join(found)


def install(factory_nav, repairs=REPAIRS):
    """{path relative to navigation/: repaired bytes} for the new card. Changes nothing itself."""
    out = {}
    for path, repair in repairs.items():
        own_path = _find(factory_nav, path)
        if own_path is None:
            raise RepairError(f"the factory card copy has no {path}")
        with open(os.path.join(factory_nav, own_path), "rb") as f:
            data = f.read()
        if hashlib.sha256(data).hexdigest() != repair.factory:
            raise RepairError(f"{own_path} is a different version from the one this repair is for")
        data = data[:repair.offset] + NEW_CODE + data[repair.offset + len(NEW_CODE):]
        if hashlib.sha256(data).hexdigest() != repair.repaired:
            raise RepairError(f"{own_path} didn't come out as expected")
        out[own_path] = data
    return out


def problems(digests, repairs=REPAIRS):
    """What's wrong with a finished card that should have the repair. digests: {path: SHA-256}."""
    on_card = {path.lower(): digest for path, digest in digests.items()}
    return [f"{path}: not the repaired version" for path, repair in repairs.items()
            if on_card.get(path) != repair.repaired]
