# 43. What the disc's signature covers

30 December 2026. **Every disc that was refused or broken in the car has a signature that no longer fits, and every disc that worked has
one that does.** No rebuilt disc before `victas25` had one that fits, so none of them has tested our streets in the car. Builds now keep
every signed byte as VDO made it.

## Measured

`DAYTON` holds an ECDSA signature over a SHA-1 hash, on the published curve secp160r2. The unit has the public key (`CAPUBKEY`), which can
only check. V9.80 checks it after the disc is opened, in `dbq`, `ca` and `tpd`. The hash runs over, in this order:

1. The start-up blocks: superblock (table 0x12), 0x13, the root (0x07), the country index (0x0B), the country record (0x0A), the
   licensing tables 0x24 and 0x27 and, on newer discs, 0x2A and 0x2C, then the edition block the root's word at 0x30 leads to (`dbq` 0x3E7F8).
   Each is unpacked by the unit's own unpacker, which clears the packing mark at bytes 6-7, and is then **cut to its packed page length**.
2. The bibliography file the volume label names at 0x308 (`BIBLIOGR`), which has the disc's number.
3. `TPD/TPD3.DIC`, then each product's `INFOnn.PSC` or, on newer discs, `TPD/META_DATA.CPR`. Every bit is flipped, and a byte
   that comes out as nought becomes 0x30 (`tpd` 0x5EEC). The other files under `TPD/` aren't signed.

Discs with a table 0x2C are checked against `DAYTON2` (`dbq` request 0x1EC, 0xBAC0). V19 has a `DAYTON` as well. It fits the same
recipe with 0x2C left out, which is what a unit that doesn't know that table would work out.

No street, place, search list or house number is signed.

### The check itself

Two ways, and they agree on every disc: the unit's own routine run in the emulator, and a separate ECDSA check. All four genuine
discs (2004, V12, V14, V19) come out valid.

| | Signature fits | In the car |
|---|---|---|
| 1, 2, 6, A, C | yes | worked |
| 3, 4, 5, 7, 10, 11, 12, B, D, E, G, H, I, K, the first Fresh Start, 3, 4 and 9 | no | refused, or loaded and broken |

What each broken disc changed: the root (3, 10, 11, 12, B, D, E and others), the country record (every rebuild, for its place index and
nationwide lists), a licence file read as blank (4), the disc's number (Fresh Start 4).

## Inferred

- **That the tester's software 0910 makes this check.** We don't have it. For: the split above, with nothing against it, and VDO
  still signing the 2012 disc the 2004 way.
- **What the driver sees when it doesn't fit.** In V9.80 the answer has been followed this far, by reading the code:
  1. `ca` sends it on as message 0x4D (at 0x31038), with 2 for good and 1 for bad.
  2. `bsi_com` takes it (at 0xa3e0). Only for a 2 does it call `cc_signature_check_ok`, which sends command 0x2D to the navigation program, `hdlbsi`.
     For a 1 it doesn't.
  3. `hdlbsi` (at 0x4f28) turns that command into a signal to itself, 0x24be, if it is in the right state.

  So navigation is told when a disc is good, and only then. What it holds back until it is told, which program shows "media error", and why some of
  these discs loaded with a blank map, haven't been traced.

## What this overturns

- Doc 30: "no checksum over the map data" and "still not a protection question". There is no checksum over the streets, but there is a signature over the start-up blocks.
- Docs 30 and 34: the theories about where the grids are, stored or zipped, and "nothing can be read past the licensing block". Disc 11, which was the case
  for that, had changed the root. Nothing now says that a map may not go on past that block, and no valid disc has shown that it may.
- Doc 37: the own number. `BIBLIOGR` is signed, so another number breaks the signature. Tried on V19 with one digit changed: it no longer fits. Builds keep the number of the disc they are made from.
- Doc 39: "nothing about our streets can refuse a disc at load, so that leaves the drive".
- Doc 42: "the pattern in the car". It put the refusals down to street tiles. Every one of those discs had a broken signature as well.

## What a build does

`carin_country` lists the signed blocks, and all the other licensing blocks (0x1F to 0x28) with them. The build gets its disc image only from
`carin_build.finished_disc`, which stops it if one of them, or any file but the map, differs. The country record says where the
place index and the nationwide lists are and how many entries each has, so the new map puts them exactly there:

| | 2004 | V12 | V14 | V19 | V19's New Zealand |
|---|---|---|---|---|---|
| Place index: entries, room | 27, 2 pages | 26, 3 pages | 28, 6 pages | 27, 10 pages | 25, in the same block |
| Airports, first letters | 8 | 7 | 10 | 11 | 7 |
| Other nationwide lists | courts, sport and car dealers, one letter each | ferry terminals, 3 | ferry terminals 3, two more of 1 | eight more, of 1 to 9 | three more, of 1 to 5 |

- A place whose first letter would be one too many is left out of the list of places. It is still found by street and place.
- Where a list needs a letter we don't have, the place's other name serves ("1770" for Seventeen Seventy).
- V19's record speaks of lists of three kinds none of our places has: concert halls, cultural centres and natural attractions (0x21, 0x22, 0x27). They
  are filled from theatres and sights, with Sydney Opera House, cultural centres and zoos first (`carin_poi.CHOSEN_FROM`).
- The second place index block that a whole country can need goes elsewhere, and the first leads to it.

Every other file also stays at its place on the disc, unless the map no longer fits in its room. Where our map packs smaller than VDO's (V19: 194 MB against 223), the rest of its room is left
blank, so a unit that still has the last disc's directory in memory finds every file.

The licensing data isn't changed, decrypted or worked around, and the signature stays VDO's own.
