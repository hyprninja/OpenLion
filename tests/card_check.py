"""Check an assembled card folder before it goes in the car.

  python tests/card_check.py <card navigation/> [<factory navigation/>]
         [--manifest <manifest.tsv>] [--skip-lookups] [--voice-pack <pack.zip>] [--repaired-map-program]

1. Every file is compared against docs/reference/manifest_sha256.tsv (the MY12
   CD_7606 card), or the manifest given with --manifest (the app passes the one it
   wrote when copying the user's card): untouched files must match, only
   replaceable tables may differ, and no file may be missing or new.
2. The new tables are read back through the decoders: every map layer's parcels
   frame cleanly, are no bigger than the factory cards' and the kd-tree reaches each
   parcel once, no road piece is without length, each wider road level is one network a car
   can drive into and out of (up to 100 km may be cut off), every ferry meets a road or another ferry at both ends, no turn
   ban leaves a driver no way on, no two roads leave a junction at the same angle, the pieces inside
   junctions are marked, every sign is on a road open in its direction, every name link lands on a road record, every .fea parcel parses, no suburb's street list is empty, names carry
   the card's own number for English, no live-traffic location points at the factory's
   roads, no two suburbs of a state look the same, no street has lost its house numbers, in
   either suburb where it runs along a border, each street's count of the other streets it meets is right, every council has a
   second name and is in the country of its cities, every city's box holds its centre,
   and CBD street lookups resolve
   (--skip-lookups for builds of a small area without the capitals).
3. A replaced POI database passes SQLite's integrity check, every row points at a
   real category and string, and every POI lies on the road map. With the factory
   folder given, its schema, compiled statements and categories must be unchanged.
4. With --voice-pack, voices/en_GB may differ from the factory files, but only as the
   pack says: every changed or added file must be what openlion.voicepack makes from
   the factory folder (or, without it, a pack clip), and the grammar's phrase table
   must read back with a valid WAV for every clip it names.
5. With --repaired-map-program, the MY13 card's two dbal_dll.dll files must be exactly
   the repaired ones (openlion.dll_repair). Without it they are protected like the rest.
"""
import argparse, collections, csv, os, sqlite3, struct, sys, time
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE)); sys.path.insert(0, HERE)
from openlion import card_rules, dll_repair, flat, graph, guidance, mapfile, mapwrite, features, osm_names, osm_poi, roads, schema, search, traffic, voice_grammar, voicepack
from openlion.build import POI_DB, REPLACEABLE, sha256
from osm_names_region import lookup

STATE_COUNTRY = 98      # offset of the country number in an auz.stt record
MOST_U_TURNS_BANNED = 0.05      # share of two-way road ends; 0.02 on the MY17 factory card, whose divided roads are two-way

ap = argparse.ArgumentParser()
ap.add_argument("card")
ap.add_argument("factory", nargs="?")
ap.add_argument("--manifest", default=os.path.join(os.path.dirname(HERE), "docs", "reference", "manifest_sha256.tsv"))
ap.add_argument("--skip-lookups", action="store_true")
ap.add_argument("--voice-pack")
ap.add_argument("--repaired-map-program", action="store_true")
ARGS = ap.parse_args()
CARD = ARGS.card
FACTORY = ARGS.factory
DB = os.path.join(CARD, "db_aunz", "db")
print(f"datamodel: Arriba {schema.use_card(DB).name}")
MANIFEST = ARGS.manifest
t0 = time.time()

man = {r["path"][len("navigation/"):]: r["sha256"] for r in csv.DictReader(open(MANIFEST), delimiter="	")}
files = set()
for dp, _, fs in os.walk(CARD):
    for f in fs:
        files.add(os.path.relpath(os.path.join(dp, f), CARD).replace(os.sep, "/"))
changed = {p for p in files & set(man) if sha256(os.path.join(CARD, p)) != man[p]}
replaceable = {r.lower() for r in REPLACEABLE}      # card folders differ in case (MY10: edb/poi)
voice_changed = {p for p in changed if ARGS.voice_pack and p.lower().startswith("voices/en_gb/")}
repaired = {p for p in changed if ARGS.repaired_map_program and p.lower() in dll_repair.REPAIRS}
protected = sorted(p for p in changed - voice_changed - repaired if p.lower() not in replaceable)
poi_rel = next((p for p in changed if p.lower() == POI_DB.lower()), None)
size = sum(os.path.getsize(os.path.join(CARD, p)) for p in files)
print(f"files: {len(files)} ({size / 1e6:.0f} MB), missing {len(set(man) - files)}, extra {len(files - set(man))}")
print(f"untouched and identical to factory: {len(files & set(man)) - len(changed)}; replaced map tables: {len(changed)}")
unrepaired = dll_repair.problems({p: sha256(os.path.join(CARD, p)) for p in repaired}) if ARGS.repaired_map_program else []
if ARGS.repaired_map_program:
    print(f"map program repair: {len(repaired)} files, problems {len(unrepaired)}")
print(f"protected files changed: {protected or 'none'}")
wrong_files = card_rules.file_problems(files, man, ["voices/en_gb/"] if ARGS.voice_pack else [])


def show(found):
    """Prints the first few problems and returns how many there are."""
    for line in found[:10]:
        print("  - " + line)
    return len(found)


show(wrong_files)


def check_voice():
    """Problems with an installed voice pack (section 4 of the docstring)."""
    out = []
    pack = voicepack.load(ARGS.voice_pack)
    added = {p for p in files - set(man) if p.lower().startswith("voices/en_gb/")}
    if FACTORY:
        rep, add, _ = voicepack.install(FACTORY, pack)
        want = {**rep, **add}
        for p in sorted(voice_changed | added):
            if p not in want:
                out.append(f"{p}: changed, but not by the voice pack")
            elif open(os.path.join(CARD, p), "rb").read() != want[p]:
                out.append(f"{p}: differs from what the voice pack makes")
        out += [f"{p}: missing" for p in sorted(set(want) - files)]
    else:
        digests = set(pack.meta["clips"].values())
        out += [f"{p}: not a voice pack clip" for p in sorted(voice_changed | added)
                if p.lower().endswith(".wav") and sha256(os.path.join(CARD, p)) not in digests]
    rel, folder = voicepack.voices_folder(CARD)
    grammar = next(n for n in os.listdir(folder) if n.lower() == voicepack.GRAMMAR.lower())
    _, table, _ = voice_grammar.read_table(open(os.path.join(folder, grammar), "rb").read())
    names = {n.lower(): n for n in os.listdir(folder)}
    for _, clip, _ in table:
        n = names.get(clip.lower() + ".wav")
        if n is None:
            out.append(f"{rel}/{clip}.wav: named by the grammar but missing")
            continue
        try:
            voicepack.check_wav(clip, open(os.path.join(folder, n), "rb").read())
        except voicepack.VoicePackError as e:
            out.append(str(e))
    print(f"voice pack {pack.name}: {len(voice_changed)} factory voice files replaced, {len(added)} added, "
          f"{len(table)} phrases, problems {len(out)}")
    return show(out)


def ends_of(seg, ends, positions, border):
    """The places of a road piece's two ends; one in another block is a border point."""
    if len(ends) == 2:
        return positions[ends[0]], positions[ends[1]]
    if seg["left_node"] is not None:
        return border[seg["left_node"]], positions[ends[0]]
    return positions[ends[0]], border[seg["right_node"]]


def drawn(ends, deltas):
    """All the points of a road piece, from its places and its shape."""
    points = [ends[0]]
    for dx, dy in deltas:
        points.append((points[-1][0] + dx, points[-1][1] + dy))
    return points + [ends[1]]


def raw(fn):
    d = open(os.path.join(DB, fn), "rb").read()
    return flat.unpack(d) if d[:4] == bytes([0x7A, 0x69, 0x70, 0x01]) else d

problems = len(protected) + len(wrong_files) + show(unrepaired) + (check_voice() if ARGS.voice_pack else 0)
rd = raw("auz.rd"); road_by_off = {r["offset"]: r for r in roads.iter_roads(rd)}; starts = set(road_by_off)
numbered = badnum = oddcode = outside = 0
house_numbers = card_rules.HouseNumbers()
met = collections.defaultdict(set)      # street record -> the street records sharing a junction with it
print(f"road records: {len(starts):,}")
seginfo = list(mapfile.load_seginfo(raw("auz.si")))
road_info = [mapfile.seginfo_fields(v) for v in seginfo]
two_way_ends = u_turns_banned = closed_in = loose_ferries = 0
one_angle = inside_junctions = signs = bad_signs = 0
english = search.name_language(raw("auz.stt"))
for layer in ("mp0", "mg1", "mg2", "mg3", "mg4"):
    data = open(os.path.join(DB, f"auz.{layer}"), "rb").read()
    m = mapfile.MapFile(data)
    leaves = []
    for (edge, lo, hi, info) in m.kd:
        if info & 8: leaves.append(lo)
        if info & 128: leaves.append(hi)
    bad = segs = names = badname = no_length = 0
    street_map = card_rules.Streets()
    chains = [0, 0]     # bans on a chain of roads, stored from the first road and from the last
    for i in range(m.pcl_cnt):
        p = mapfile.Parcel(m.parcel(i))
        P = p.positions(); ns = p.nodes(); S = p.segments()
        shapes = p.shapes(); p.speed_limits()
        for t in p.turn_restrictions():
            chains[t["direction"]] += 1
        border, lines = p.positions("exc_pos"), {}
        for s, ends in p.seg_ends().items():
            no_length += len(ends) == 2 and P[ends[0]] == P[ends[1]] and not (s < len(shapes) and shapes[s])
            if layer == "mp0":
                places = ends_of(S[s], ends, P, border)
                street_map.add(*places, S[s]["length_ft"])
                lines[s] = drawn(places, shapes[s] if s < len(shapes) else ())
        bad += not (p._node_end == p.offs["seg"][0] and p._seg_end == p.offs["attr"][0] and len(P) == len(ns))
        segs += len(S)
        if layer == "mp0":
            streets_of, links_of = collections.defaultdict(set), collections.defaultdict(list)
            for nl in p.name_links():
                streets_of[nl["seg"]].add(nl["road_off"])
                names += 1; badname += nl["road_off"] not in starts
                hn = mapwrite.decode_range(nl["kind"], nl["range"])
                if road_by_off.get(nl["road_off"], {}).get("names"):
                    links_of[nl["seg"]].append((nl["road_off"], road_by_off[nl["road_off"]]["names"][0][0], hn))
                if hn and nl["road_off"] in starts:
                    # a house-number range. Negative numbers mean a broken encoding; rare side
                    # codes and ranges past the street's max are info only (the factory has both)
                    numbered += 1
                    code, base, delta = hn
                    r = road_by_off[nl["road_off"]]
                    lo, hi = min(base, base + delta), max(base, base + delta)
                    inside = (r["minNumber"] <= lo and hi <= r["maxNumber"]) if "maxNumber" in r else r["hasNumbers"] == 1
                    badnum += lo < 0
                    oddcode += code not in mapwrite.HN_SIDE
                    outside += not inside
            for links in links_of.values():
                house_numbers.add_piece(links)
            inside_junctions += sum(road_info[mapfile.seginfo_index(s)]["landmark"] == guidance.INSIDE_JUNCTION for s in S)
            for sign in mapfile.signposts(p.r):
                signs += 1
                bad_signs += not card_rules.sound_sign(sign, road_info[mapfile.seginfo_index(S[sign["seg"]])], english)
            for here, node in zip(P, ns):
                streets = set().union(*(streets_of[s] for s in node["segs"])) if not node.get("continuation") else ()
                for street in streets:
                    met[street] |= streets
                arms = [road_info[mapfile.seginfo_index(S[s])] for s in node["segs"]]
                ends = [node["hands"] >> arm & 1 for arm in range(len(arms))]       # 1: the road's right end is here
                one_angle += card_rules.at_one_angle(here, [lines[s][-2 if end else 1] for s, end in zip(node["segs"], ends)])
                loose_ferries += card_rules.loose_ferry(info["class"] for info in arms)
                exits = [info[("drivable_lower", "drivable_upper")[end]] for info, end in zip(arms, ends)]
                for arm, s in enumerate(node["segs"] if len(arms) > 1 else ()):
                    banned = (S[s]["restr"] or (0, 0))[ends[arm]]
                    arrives = arms[arm][("drivable_upper", "drivable_lower")[ends[arm]]]
                    closed_in += bool(arrives and card_rules.closed_in(exits, banned))
                    if arrives and exits[arm]:
                        two_way_ends += 1
                        u_turns_banned += banned >> arm & 1
    kd_ok = sorted(leaves) == list(range(m.pcl_cnt))
    blocks = [(raw_bytes, stored) for _, raw_bytes, stored in m.handles]
    # the factory stores each ban from both ends; from one end only, plain turn bans are in the wrong list
    one_ended = sum(chains) if 0 in chains else 0
    problems += (not kd_ok) + bad + badname + badnum + no_length + one_ended
    extra = (f", {names:,} name links ({badname} not at a road record), {numbered:,} with house numbers "
             f"({badnum} negative; info: {oddcode} other side codes, {outside} past the street's numbers)"
             ) if layer == "mp0" else ""
    print(f"{layer}: {m.pcl_cnt:,} parcels, kd tree reaches each once: {kd_ok}, framing bad: {bad}, segments {segs:,} "
          f"({no_length} without length){extra}, "
          f"largest parcel {max(b[0] for b in blocks):,} B")
    problems += show(card_rules.size_problems(layer, blocks, card_rules.FACTORY_ROAD_BLOCK))
    if layer == "mp0":
        landmass, big_landmasses = street_map.landmasses()
    else:
        cut_off, found = card_rules.level_problems(layer, graph.extract(data), m.layer, seginfo, landmass, big_landmasses)
        print(f"  cut off from the main network: {cut_off:,.1f} km")
        problems += show(found)

print(f"ferries with a loose end: {loose_ferries}, roads with every way on banned: {closed_in}")
problems += loose_ferries + closed_in
print(f"junctions with two roads at one angle: {one_angle}, road pieces inside a junction: {inside_junctions:,}, "
      f"signs: {signs:,} ({bad_signs} unsound)")
problems += one_angle + bad_signs + (not inside_junctions and not ARGS.skip_lookups)
print(f"U-turns banned on two-way roads: {u_turns_banned:,} of {two_way_ends:,}")
problems += u_turns_banned > two_way_ends * MOST_U_TURNS_BANNED

ff = features.FeatureFile(open(os.path.join(DB, "auz.fea"), "rb").read())
nf = errs = 0
for k, lv in enumerate(ff.levels):
    for iy in range(lv["cnt_y"]):
        for ix in range(lv["cnt_x"]):
            try:
                nf += len(ff.features(k, ix, iy))
            except Exception:
                errs += 1
problems += errs
print(f"fea: {len(ff.levels)} levels, {nf:,} features, parse errors {errs}, "
      f"largest parcel {max(raw_bytes for lv in ff.levels for _, raw_bytes, _ in lv['parcels']):,} B")
for k, lv in enumerate(ff.levels):
    problems += show(card_rules.size_problems(f"fea level {k}", [p[1:] for p in lv["parcels"]],
                                              card_rules.FACTORY_FEATURE_BLOCK))

tables = {fn: raw(fn) for fn in ("auz.str", "auz.cty", "auz.cl", "auz.ct", "auz.rl", "auz.rt", "auz.rd")}
wrong_language = sum(lang != (osm_names.NO_LANGUAGE if text.startswith(b"[") else english)
                     for _, lang, text in roads.parse_strings(tables["auz.str"]))
counties = {c["countyID"]: c for c in map(search.parse_county, search.records(raw("auz.cny"), search.RECORD_SIZES["cny"]))}
wrong_language += sum((c["trans1"], c["trans2"]) != (english, english) for c in counties.values())
empty_lists = sum(t["listID_end"] < t["listID_start"] for t in search.parse_trees(tables["auz.rt"]).values())
factory_roads = len(traffic.road_pieces(raw("auz.tmc")))
print(f"names in another language than the card's English: {wrong_language}, suburbs with an empty street list: {empty_lists}, "
      f"factory road pieces in the live-traffic table: {factory_roads:,}")
problems += wrong_language + empty_lists + factory_roads
wrong_counts = sum(road_by_off[street]["intersectionCount"] != len(streets) - 1 for street, streets in met.items()
                   if street in road_by_off)
unnamed = sum(not c["phonetic"] for c in counties.values())
state_country = [struct.unpack_from("<H", r, STATE_COUNTRY)[0] for r in search.records(raw("auz.stt"), search.RECORD_SIZES["stt"])]
cities = search.parse_cities(tables["auz.cty"])
abroad = sum(state_country[counties[c["countyID"]]["stateID"]] != c["cataloglistIdFirst"] for c in cities)
off_centre = sum(not (c["cover"][0] <= c["centre"][0] <= c["cover"][2] and c["cover"][1] <= c["centre"][1] <= c["cover"][3])
                 for c in cities)
names_at = {o: text.decode("latin-1") for o, _, text in roads.parse_strings(tables["auz.str"])}
state_names = [search._name(r[25:61]) for r in search.records(raw("auz.stt"), search.RECORD_SIZES["stt"])]
alike = card_rules.look_alike_problems((names_at[c["name_offsets"][0]], state_names[counties[c["countyID"]]["stateID"]]) for c in cities)
promised = {off for off, r in road_by_off.items() if r["names"] and (r.get("maxNumber") or r.get("hasNumbers"))}
lost = house_numbers.problems(promised, lambda off: names_at[road_by_off[off]["names"][0][0]])
print(f"suburbs that look the same as another in their state: {len(alike)}, streets that lost house numbers: {len(lost)} of {len(promised):,}")
problems += show(alike) + show(lost)
print(f"streets with a wrong count of the streets they meet: {wrong_counts:,} of {len(met):,}, councils without a second name: "
      f"{unnamed}, cities in another country's council: {abroad}, cities whose box misses their centre: {off_centre}")
problems += wrong_counts + unnamed + abroad + off_centre
# CBD streets of each country that has cities on the card (an empty catalog's tree is root-only)
LOOKUPS = {0: (("SYDNEY", "GEORGE STREET"), ("MELBOURNE", "SWANSTON STREET"), ("BRISBANE CITY", "QUEEN STREET"),
               ("PERTH (WESTERN AUSTRALIA)", "HAY STREET"), ("ADELAIDE", "KING WILLIAM STREET"),
               ("HOBART", "ELIZABETH STREET"), ("DARWIN CITY", "MITCHELL STREET"), ("CANBERRA", "NORTHBOURNE AVENUE"),
               ("BRADDON, CANBERRA", "LONSDALE STREET")),
           1: (("AUCKLAND", "QUEEN STREET"), ("WELLINGTON", "LAMBTON QUAY"), ("CHRISTCHURCH", "COLOMBO STREET"),
               ("HAMILTON", "VICTORIA STREET"), ("DUNEDIN", "GEORGE STREET"), ("PONSONBY, AUCKLAND", "PONSONBY ROAD"))}
city_trees = list(search.parse_trees(tables["auz.ct"]).values())
for cat, queries in LOOKUPS.items():
    if cat >= len(city_trees) or len(city_trees[cat]["nodes"]) <= 2:
        print(f"  catalog {cat}: no cities on this card")
        continue
    for city, street in queries:
        r = lookup(tables, city, street, cat)
        print("  lookup", r[0] if isinstance(r, tuple) else r)
        problems += not isinstance(r, tuple) and not ARGS.skip_lookups   # printed, not counted, for small areas
if poi_rel:
    con = sqlite3.connect(f"file:{os.path.join(CARD, poi_rel)}?mode=ro", uri=True)
    q = lambda sql, args=(): con.execute(sql, args).fetchall()
    integ = q("pragma integrity_check")[0][0]
    n = q("select count(*) from Poi_BaseAttributes")[0][0]
    orphans = q("select count(*) from Poi_BaseAttributes where PoiPartition_ID not in "
                "(select PoiPartition_ID from PoiPartition_BaseAttributes)")[0][0]
    cols = ("HouseNumber_String_ID", "Street_String_ID", "Village_String_ID", "City_String_ID", "Region_String_ID",
            "Country_String_ID", "IsoCountry_String_ID", "PhoneNumber_String_ID")
    dangling = q("select count(*) from Poi_BaseAttributes where Name_String_ID not in (select String_ID from String_BaseAttributes)")[0][0]
    for c in cols:
        dangling += q(f"select count(*) from Poi_AddressAttributes where {c} is not null and "
                      f"{c} not in (select String_ID from String_BaseAttributes)")[0][0]
    no_alert = q("select count(*) from Poi_BaseAttributes where Poi_ID not in (select Poi_ID from Poi_AlertAttributes)")[0][0]
    # Road-sense alert categories (looked up by name: IDs differ per card). "camera" holds the speed
    # cameras (cameras.py), each with a camera type; direction and speed limit can be empty, as on the
    # factory cards (MY12: 16 of 1,037 cameras have no direction, 88 no speed limit). "school zone",
    # "school point" and "railway" (alerts.py) carry a time stamp and no camera type; school zones and
    # points a speed limit, crossings none. "blackspot" and "check speed" stay empty. A POI breaking
    # these rules is one filed under the wrong ID.
    cats = osm_poi.card_categories(con)
    empty_ids = [cid for name, cid in cats.items() if name in osm_poi.ROAD_SENSE and name not in osm_poi.FILLED_ALERTS]
    in_alert = q("select count(*) from Poi_BaseAttributes where PoiPartition_ID in "
                 f"({','.join(map(str, empty_ids)) or 'NULL'})")[0][0]
    rules = {"camera": "a.CameraType is null",
             "school zone": "a.TimeStamp is null or a.SpeedLimit is null or a.Direction is not null "
                            "or a.CameraType is not null",
             "school point": "a.TimeStamp is null or a.SpeedLimit is null or a.CameraType is not null",
             "railway": "a.TimeStamp is null or a.SpeedLimit is not null or a.CameraType is not null"}
    in_alert += q("select count(*) from Poi_AlertAttributes where Direction = 0")[0][0]    # north is 1
    alert_counts = {}
    for name, bad in rules.items():
        if name not in cats:
            continue
        in_alert += q("select count(*) from Poi_BaseAttributes b left join Poi_AlertAttributes a using (Poi_ID) "
                      f"where b.PoiPartition_ID = ? and ({bad})", (cats[name],))[0][0]
        alert_counts[name] = q("select count(*) from Poi_BaseAttributes where PoiPartition_ID = ?",
                               (cats[name],))[0][0]
    print("road-sense POIs: " + ", ".join(f"{k} {v:,}" for k, v in alert_counts.items()))
    mp0 = mapfile.MapFile(open(os.path.join(DB, "auz.mp0"), "rb").read())
    outside = 0
    for (v,) in con.execute("select Coordinate from Poi_BaseAttributes"):
        x, y = osm_poi.unmorton(v)
        m = 10000   # 10 km: coastal POIs can lie a little beyond the last road
        outside += not (mp0.min_long - m <= x <= mp0.max_long + m and mp0.min_lat - m <= y <= mp0.max_lat + m)
    con.close()
    kept = osm_poi.compare_schema(os.path.join(FACTORY, poi_rel), os.path.join(CARD, poi_rel)) if FACTORY else None
    print(f"POIs: {n:,}, integrity {integ}, bad category {orphans}, dangling strings {dangling}, "
          f"missing alert rows {no_alert}, bad road-sense POIs {in_alert}, beyond the road map {outside}, "
          f"factory structure changed: {kept if kept is not None else 'not checked'}")
    problems += (integ != "ok") + orphans + dangling + no_alert + in_alert + outside + len(kept or [])
print(f"{problems} problems, {time.time() - t0:.0f}s")
sys.exit(1 if problems else 0)
