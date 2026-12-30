# 44. Keeping New Zealand on V19

The 2012 disc, V19, covers Australia and New Zealand. Its country record is signed and speaks of both, so the new map has to have both
([doc 43](43_what_the_discs_signature_covers.md)). New Zealand stays exactly as VDO made it: the same blocks at the same addresses. Only Australia is new.

`carin_kept` finds what New Zealand needs by following it from the country record and the map's grids:

| | On V19 |
|---|---|
| Streets, points of interest, zoomed-out roads | the grid squares east of 160 degrees. The last Australian square is at 153.6 and the first other one at 164.1 |
| Places, streets and points of interest in the search | whatever its slices of the indexes lead to |
| House numbers | those of a street tile that stays, and the block they go on in |
| House numbers in VDO's own packing (56 blocks) | all, because the builder can't read which country they are for |
| **In all** | **5,526 blocks, 30.2 MB, in 61 stretches** |

Four kinds of block have entries for both countries: the place index, the index of points of interest, the grids and the places traffic messages
speak of. In the first three, New
Zealand's entries stay at their offsets and ours go in the room before them (789 and 35 entries).

`Kept.check` compares every block and entry that stays with VDO's, byte for byte, and stops the build if one differs. Traffic places are left to
`unlink_traffic`, which every finished disc goes through.

Checked by following every link inside what is kept: 5,581,815 runs of house numbers and about 95,000 links between tiles, streets, turns
and numbers. None leads outside it. Blocks of places, streets and points of interest
are also chained to the next and the one before: three runs of points of
interest, and one each of places and streets. Each is whole. Its ends lead out, as on V19, to
addresses that now hold something of ours. The ends of a list come from its index, never from the end of a run.

On the finished disc, against VDO's V19, in the unit's own V9.80 code: seven trips are the same road for road, and 18,423 searches for towns, streets
and nationwide places give the same answers.

Three of the kept search blocks also hold entries of VDO's old Australia. They lead nowhere now, and nothing leads to them. `carin_check.py` counts them, as
3,818 `trie_leaf_target_bad`.

Traffic messages keep their places in New Zealand, and lose the ones in Australia as on the other discs
([doc 41](41_reading_the_firmware_for_what_is_left.md)).
