# Phase 29: The MY13 card (5.2.1 with truck lists)

Date: 2026-12-11. Modules: `openlion/schema.py`; tests `tests/test_my13.py`. App: card name and `cdrom.txt` parsing (`CardNames.cs`, `NavigationCard.cs`).

A copy of a MY13 card arrived. The app's compatibility check stopped before reading any table: "unknown parcel layout (pcl_offs size 330)". It blamed `au.mod`; such errors now name the map file they come from (`auz.mp0`). The cause is a fifth parcel layout, which sits between MY12's 5.2.1 and MY17's 5.3.

## The card

| | MY12 card | MY13 card |
|---|---|---|
| Volume | CD_7597 (= CD_7606 + CD_7335) | CD_7924 (= CD_7922 + CD_7335) |
| Data | Navteq AUNZ 2010Q3 | Navteq AUNZ 2012Q1 (14.8.2012) |
| Customer version | GMH 2011 | GMH 2012 |
| DBAL | V8.4_V9.1 | V8.6_V9.3 |
| `au.mod` datamodel | Arriba 5.2.1 | Arriba 5.2.1 (same text) |
| `pcl_offs` (parcel header) | 318 bytes (159 u16) | **330 bytes (165 u16)** |
| mp0 | 6,819 parcels | 7,613 parcels |
| `db_ag` | AG 2009Q4, CD_7335 | the same files, byte for byte |

Like MY12, the card has a `cdrom.txt` and both `db_aunz` and `db_ag`. Folder and file names are upper case (`NAVIGATION/DB_AUNZ/DB/AUZ.MP0`). OpenLion already matches paths without regard to case (report 21).

## What changed (from a diff of the MY12 and MY13 `au.mod` files)

**Parcel header, 159 → 165 u16.** The same six fields that 5.3 added follow `adas_oot_cnt`: `truck_list`, `truck_cnt`, `truck_speed_list`, `truck_speed_cnt`, `truck_oot_list` and `truck_oot_cnt`. Unlike 5.3, `tmcp_list`/`tmcp_size` stay. The 76-u16 trailer is unchanged. That is 89 named fields + 76 = 165, so `pos_list` = 330 identifies the layout by itself (`schema.for_parcel()`), and `schema.use_card()` picks `V521_TRUCK` from the first `auz.mp0` parcel, as it does for MY10 and MY15.

**Map header.** It's still the 5.2.1 form: `max_tmcp_chain_len` and `max_tmcp_location_size` (both 0), not 5.3's `maxPclId`. mp0's `byte_cnt` is the parcel-data size, as on MY12.

**Speed limits.** `adas` and `adas_speed` name the same optional fields as 5.3 (`speed_restricted_rl/lr`, `is_direction`, `direction`). Unlike other 5.2.1 cards, the factory data uses them: 123,249 `adas` records carry a speed against the digitising direction and 122,592 one along it. The decoder already reads these bits (report 19), so nothing changes.

**Truck lists** are described in full in `au.mod`, but every parcel has `truck_cnt`, `truck_speed_cnt` and `truck_oot_cnt` = 0. `tmcp_size` is 0 too. OSM builds leave all of them empty.

**Unchanged:** road records (29 bytes, `u16 maxNumber, u16 minNumber`), road names, the search tables and the fea feature file. The separate postcode tables (`pmm`, `pmc`, `pmp`) are no longer described, as on MY17. OpenLion doesn't write them.

## `cdrom.txt`

MY13's `cdrom.txt` names the AUNZ database on a bare `db: AUNZ(2012Q1)` line under "Sub Volume 1", where MY12 writes `db_aunz:`. The Arabian Gulf one still says `db_ag:`. The app only started a database entry on `db_xxx:` lines, so the factory-card step would have listed only `db_ag`. `NavigationCard.Parse` now takes the folder from the name on a bare `db:` line ("AUNZ(2012Q1)" → `db_aunz`). The card shows as **MY13 (CD_7924)**.

## Result

`python -m openlion.compat <MY13 card>/NAVIGATION`: **all 19 tables are re-created byte for byte**, including all 7,613 mp0 parcels. `db_ag` fails on its map files (`agz.mp0`, `agz.mg1`–`mg4`), exactly as the identical `db_ag` on MY12 does. OpenLion never rewrites `db_ag`; the build copies it unchanged.

`python -m openlion.build <MY13 card>/NAVIGATION <out> --identity`: 724 files copied unchanged and 19 tables rebuilt, all 19 byte-identical. `tests/card_check.py` on that folder (against a manifest of the card itself): every parcel in every layer frames cleanly, the kd-tree reaches each parcel once, all 4,764,887 name links land on a road record and all 632,628 fea features parse.

The CBD lookups find George St, Swanston St, Hay St, King William St, Elizabeth St (Hobart), Lonsdale St (Braddon) and Ponsonby Rd. Four that MY12 finds (Northbourne Ave, Lambton Quay, Colombo St and Victoria St in Hamilton) miss on MY13. This is the 2012Q1 data, not the decoders. MY13 has one city-list entry for CANBERRA, WELLINGTON, CHRISTCHURCH and HAMILTON, and those streets aren't in their road trees. They're filed under suburbs instead: Northbourne Avenue under "CITY, CANBERRA", "BRADDON, CANBERRA", "TURNER, CANBERRA" and others; Lambton Quay under "WELLINGTON CENTRAL, WELLINGTON" and "PIPITEA, WELLINGTON"; Colombo Street under "CHRISTCHURCH CENTRAL, CHRISTCHURCH" and others. The Brisbane, Darwin, Auckland and Dunedin lookups miss on MY12 too.

**OSM build for MY13 (ACT, `make_card --bbox 149.05 -35.35 149.20 -35.22`, checked against the card's own manifest):** the layout is detected as 5.2.1+truck, and 17 tables plus the POI database are written. All mp0 and mg parcels have the 330-byte header. The card check reports **0 problems**:
- 721 files identical to factory, 18 replaced, no protected file changed. The 4 extra files are Finder `.DS_Store` files in the copy the card was checked from.
- 2,670 road records and 64 mp0 parcels, all framing cleanly, with all 23,691 name links on a road record.
- 14,954 fea features.
- 2,692 POIs. The factory POI structure is unchanged and no POIs are in the wrong road-sense category.
- Northbourne Avenue and Lonsdale Street both look up.

The build took 20 minutes from cold.

`tests/test_my13.py` covers the layout (field order, sizes distinct from the other layouts), a parcel round trip with directional speeds, and `use_card()` picking each layout from a synthetic `auz.mp0`.

## Not done

- Not yet tested in a car.
- Directional speeds are read and kept, but OSM builds don't fill them yet (as on MY17, report 19).
