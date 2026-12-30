"""OSM extract -> every replaceable map table, ready for build.py.

Usage:
  python -m openlion.pipeline <extract.osm.pbf> <factory navigation/db_aunz/db> <out dir>
         [--extract NZ=<extract.osm.pbf> ...] [--bbox lon0 lat0 lon1 lat1] [--lookup CITY STREET ...]

The first extract may be prefixed with its country (AU=..., NZ=...); a bare path is
Australia. --extract adds more countries (see countries.py).

Slow OSM reads are cached as pickles in <out dir>. Output tables go to <out dir>/db/
with the factory file names, packed (FLAT) exactly as on the card, and the POI
database to <out dir>/edb/POI/aunz_sql.db3.
"""
import argparse
import collections
import gc
import hashlib
import json
import os
import pickle
import queue
import struct
import sys
import time

if not __package__:
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from openlion import (alerts, cameras, countries, exit_signs, flat, gov_addr, gov_nz, gov_speed, graph, layers,  # noqa: E402
                      main_roads, mapfile, memory, osm_addr, osm_fea, osm_import, osm_names, osm_poi, place_streets, resources,
                      road_choice, schema, search, tiler, traffic)
from openlion.common import DamagedTable, build_header  # noqa: E402

AU_BBOX = (9000000, -4810918, 17998594, -726427)   # factory map extent (deg * 1e5)


# Stage names passed to run()'s stage callback, in order.
STAGES = ("roads", "graph", "boundaries", "names", "layers", "fea_read", "fea0", "fea1", "fea2",
          "fea3", "fea4", "fea_pack", "pois_read", "pois", "write")


# stage and read processes log against the build's start, not their own
os.environ.setdefault("OPENLION_T0", str(time.time()))


def log(msg, t0=[float(os.environ["OPENLION_T0"])]):
    p = memory.process()["private"]
    print(f"[{time.time() - t0[0]:6.0f}s] {msg}  (mem {memory.gb(p)}, free {memory.gb(memory.available())})",
          flush=True)


# Cache files are pickles, and unpickling can run code, so only files this pipeline
# wrote are loaded: each has a SHA-256 sidecar written with it. A file without one, or
# that no longer matches it (corrupt, hand-edited, older version), is deleted and re-read.

def _sidecar(path):
    return path + ".sha256"


def _file_sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 22), b""):
            h.update(block)
    return h.hexdigest()


def cache_ok(path):
    """True if the cache file exists and matches its sidecar; otherwise removes both."""
    if not os.path.exists(path):
        return False
    try:
        with open(_sidecar(path), encoding="ascii") as f:
            want = f.read().strip()
    except (OSError, ValueError):
        want = ""
    if want and want == _file_sha256(path):
        return True
    for p in (path, _sidecar(path)):
        try:
            os.remove(p)
        except OSError:
            pass
    return False


def save_cache(path, v):
    tmp = path + ".tmp"          # a run killed mid-write must not leave a broken cache
    with open(tmp, "wb") as f:
        pickle.dump(v, f, protocol=5)
    with open(_sidecar(path) + ".tmp", "w", encoding="ascii") as f:
        f.write(_file_sha256(tmp))
    os.replace(_sidecar(path) + ".tmp", _sidecar(path))
    os.replace(tmp, path)


def load_cache(path):
    if not cache_ok(path):
        raise RuntimeError(f"cache file {os.path.basename(path)} is missing or was changed; run the build again")
    with open(path, "rb") as f:
        return pickle.load(f)


def cached(path, fn):
    if cache_ok(path):
        with open(path, "rb") as f:
            return pickle.load(f)
    v = fn()
    save_cache(path, v)
    return v


def inputs_of(pbf):
    """A path, or [(Country, path)] / ["NZ=path", ...] -> [(Country, path)] in catalog order."""
    items = [pbf] if isinstance(pbf, (str, os.PathLike)) else list(pbf)
    out = [countries.parse_input(os.fspath(p)) if not isinstance(p, tuple) else p for p in items]
    codes = [c.code for c, _ in out]
    if len(set(codes)) != len(codes):
        raise ValueError(f"one extract per country, got {codes}")
    return sorted(out, key=lambda cp: cp[0].catalog)


def run(pbf, db, out, bbox=None, lookups=(), stage=None, memory_mode=None, speed_zones=(), gov_cameras=(),
        addresses=None, alert_lists=(), nz_addresses=None, nz_suburbs=None, speed_cameras=True, road_alerts=True):
    """pbf: one Australian extract, or [(Country, path)] (see inputs_of).
    speed_zones: government speed zone files (gov_speed.py) that fill in limits OSM lacks.
    gov_cameras: government camera lists (gov_cameras.py); other states get OSM's cameras.
    addresses: a G-NAF zip (gov_addr.py); its house numbers fill streets OSM has none on.
    alert_lists: official school zone and level crossing lists (alerts.py); OSM elsewhere.
    nz_addresses / nz_suburbs: LINZ files (gov_nz.py) for New Zealand house numbers and
    suburb boundaries.
    speed_cameras / road_alerts: False leaves the speed cameras, or the school zones and level
    crossings, off the card.
    stage: optional callback, called with a name from STAGES as each stage starts.
    memory_mode: "low", "high" or None (decide from free RAM; see resources.py)."""
    os.makedirs(os.path.join(out, "db"), exist_ok=True)
    sch = schema.use_card(db)   # write tables in the card's own datamodel
    log(f"datamodel: Arriba {sch.name}")
    region = bbox or AU_BBOX
    app_stage = stage or (lambda name: None)
    sampler = memory.Sampler()
    log(f"memory: {memory.gb(memory.total())} installed, {memory.gb(memory.available())} free")
    plan = resources.make_plan(memory_mode)
    log(plan.describe())

    def stage(name):
        """App progress stage (from STAGES) and a memory-profile step."""
        sampler.stage(name)
        if name in STAGES:
            app_stage(name)

    try:
        return _run(pbf, db, out, bbox, lookups, stage, region, plan, speed_zones, gov_cameras, addresses,
                    alert_lists, nz_addresses, nz_suburbs, speed_cameras, road_alerts)
    finally:
        sampler.stop()
        log("peak memory per step: " + ", ".join(f"{k} {memory.gb(v)}" for k, v in sampler.peaks().items()))
        log(f"lowest free RAM during the build: {memory.gb(sampler.min_avail or 0)}")


# OSM reads, each cached per country as <name>_<CODE>.pickle. Bump a name when the
# reader's output format changes so stale caches are never loaded (boundaries4: Area
# gained `town` in 1.5 without a bump, so 1.4 crashed on 1.5/1.6 caches). An installed
# engine also keys the cache on its release (make_card.reset_cache), so a missed bump
# only bites developer runs.
READS = ("roads5", "boundaries4", "places3", "fea2", "pois3", "cams1", "addr1", "alerts2")
GNAF = "gnaf1"                       # the G-NAF read (Australia only), when asked for
CACHES = READS + ("overview4", GNAF)  # overview4: written alongside roads5


def _read(name, code, path, region, node_index):
    cn = countries.BY_CODE[code]
    if name == "roads5":
        # only what lies on the map (the AU extract has Heard Island, NZ's the Chathams)
        return road_choice.finish(osm_import.read(path, region, node_index=node_index))
    if name == "boundaries4":
        return osm_names.read_boundaries(path, region, cn.boundary_levels, cn.catalog, node_index=node_index)
    if name == "places3":
        if cn.localities != "places":
            return [], []
        return osm_names.read_places(path, region, cn.catalog, node_index=node_index)
    if name == "fea2":
        return osm_fea.read(path, region, node_index=node_index)
    if name == "pois3":
        return osm_poi.read(path, region, node_index=node_index)
    if name == "cams1":
        return cameras.read_osm(path, region)
    if name == "addr1":
        return osm_addr.read(path, region, node_index=node_index)
    if name == "alerts2":
        return alerts.read_osm(path, region)
    if name == GNAF:
        return gov_addr.read(path, region)
    raise ValueError(name)


def _index_file(node_index):
    """The file behind an on-disk osmium index ("sparse_file_array,<path>"), else None."""
    kind, _, path = node_index.partition(",")
    return path if kind.endswith("_file_array") and path else None


def _read_job(job):
    """One OSM read in its own worker process: run it and write its cache file.
    The process ends after one job (max_tasks_per_child=1), which closes osmium's
    index file and hands all of the read's memory back to Windows."""
    name, code, path, region, cache, node_index = job
    t = time.time()
    res = cached(cache, lambda: _read(name, code, path, region, node_index))
    if name == "roads5":     # the background map's share, so it needn't load every road
        cached(_overview_cache(cache), lambda: _road_lines(res, with_ids=True))
    res = None
    gc.collect()
    idx = _index_file(node_index)
    if idx:
        _remove(idx)
    return name, code, time.time() - t, memory.process()["peak_private"]


def _remove(path, tries=20):
    """Delete a file; on Windows a just-ended worker may hold it for a moment."""
    for _ in range(tries):
        try:
            os.remove(path)
            return True
        except FileNotFoundError:
            return True
        except OSError:
            time.sleep(0.5)
    return False


# ---- stage processes ---------------------------------------------------------
# Each heavy stage runs in a process of its own and leaves its results on disk. When
# it ends, all its memory goes back to Windows (Python keeps freed memory for itself
# while it runs), so the build's peak is the biggest single stage, not the sum. The
# main process only coordinates. Stages talk to it through a queue:
#   ("stage", name)        progress, a name from STAGES
#   ("poi_box", box)       the road map's extent, for the POI stage; its streets are on disk by then
#   ("peaks", label, {})   the stage's memory profile, at its end
#   ("done", label)        the stage finished; ("error", label, text) it failed


class _Ctx:
    """What a stage process needs to know (picklable)."""

    def __init__(self, inputs, db, out, region, plan, lookups, speed_zones=(), gov_cameras=(), addresses=None,
                 alert_lists=(), nz_addresses=None, nz_suburbs=None, speed_cameras=True, road_alerts=True):
        self.inputs = [(cn.code, p) for cn, p in inputs]
        self.alert_lists = list(alert_lists)
        self.nz_addresses, self.nz_suburbs = nz_addresses, nz_suburbs
        self.speed_cameras, self.road_alerts = speed_cameras, road_alerts
        self.speed_zones = list(speed_zones)
        self.gov_cameras = list(gov_cameras)
        self.addresses = addresses
        self.db, self.out, self.region, self.plan, self.lookups = db, out, region, plan, list(lookups)
        self.poi_box = None      # set from the roads stage's message before the POI stage starts

    def countries(self):
        return [(countries.BY_CODE[code], p) for code, p in self.inputs]

    def gnaf_wanted(self):
        """G-NAF given, and Australia is on the card (G-NAF has only Australian addresses)."""
        return bool(self.addresses) and any(code == "AU" for code, _ in self.inputs)

    def has(self, code):
        return any(c == code for c, _ in self.inputs)

    def localities(self):
        """Every country's boundary areas and place points, plus LINZ's NZ suburbs."""
        areas, places = [], []
        for cn, a in self.per_country("boundaries4"):
            areas += a
        for cn, (a, pts) in self.per_country("places3"):
            areas += a
            places += pts
        if self.nz_suburbs and self.has("NZ"):
            linz = gov_nz.read_suburbs(self.nz_suburbs, countries.NZ.catalog, self.region)
            log(f"LINZ suburbs and localities: {len(linz):,} (OSM places kept where LINZ has none)")
            areas += linz
        return areas, places

    def cache(self, name, cn):
        return os.path.join(self.out, f"{name}_{cn.code}.pickle")

    def per_country(self, name):
        """[(country, read result)] from the cache files the read workers wrote."""
        res = []
        for cn, _ in self.countries():
            res.append((cn, load_cache(self.cache(name, cn))))
        return res

    def raw(self, fn):
        d = open(os.path.join(self.db, fn), "rb").read()
        try:
            return flat.unpack(d) if d[:4] == b"zip\x01" else d
        except DamagedTable as e:
            raise DamagedTable(f"{fn}: {e}") from None

    def write(self, name, blob):
        if not name.startswith("au.") and name not in MAP_FILES:
            blob = flat.pack(blob)
        with open(os.path.join(self.out, "db", name), "wb") as f:
            f.write(blob)


MAP_FILES = ("auz.mp0", "auz.mg1", "auz.mg2", "auz.mg3", "auz.mg4", "auz.fea")


def _stage_main(fn, label, ctx, q):
    """Entry point of a stage process."""
    schema.use_card(ctx.db)
    sampler = memory.Sampler()

    def stage(name):
        sampler.stage(name)
        q.put(("stage", name))

    try:
        fn(ctx, stage, q)
        sampler.stop()
        q.put(("peaks", label, sampler.peaks()))
        q.put(("done", label))
    except DamagedTable as e:
        q.put(("damaged", label, str(e)))
    except BaseException:
        import traceback
        q.put(("error", label, traceback.format_exc()))


def _road_lines(c, with_ids=False):
    """The overview roads for the background map: (rank, class, ref, xy, bbox), plus the
    way id first when with_ids (to drop ways two extracts share, as osm_import.merge does)."""
    out = []
    for wid, tags, pts in c.ways:
        r = osm_import.road_rank(tags)
        if r >= 2:
            xy = pts.xy
            item = (r, osm_import.HIGHWAY[tags["highway"]][1], tags.get("ref"), xy,
                    (min(xy[0::2]), min(xy[1::2]), max(xy[0::2]), max(xy[1::2])))
            out.append((wid,) + item if with_ids else item)
    return out


def _overview_cache(roads_cache):
    return roads_cache.replace("roads5_", "overview4_")


def _roads_stage(ctx, stage, q):
    """Road network -> names and search tables, seginfo, routing layers mp0, mg1-4."""
    stage("roads")
    ctx.write("auz.tmc", traffic.clear(ctx.raw("auz.tmc")))
    c = osm_import.merge([(cn.catalog, col) for cn, col in ctx.per_country("roads5")])
    log(f"roads: {len(c.ways):,} ways, {len(c.restrictions):,} restriction relations")
    fill = None
    if ctx.speed_zones:
        stage("speed_zones")
        zones = [gov_speed.load(p, ctx.out) for p in ctx.speed_zones]
        def kind(z):
            return "zones" if isinstance(z, gov_speed.AreaIndex) else "lines"
        log("speed zones: " + ", ".join(f"{os.path.basename(p)} ({len(z.speeds):,} {kind(z)})"
                                        for p, z in zip(ctx.speed_zones, zones)))
        fill = gov_speed.first_of(zones)
    _place_cameras(ctx, c)
    _place_alerts(ctx, c)
    stage("graph")
    g, si, st = osm_import.build_graph(c, consume=True, speed_fill=fill)
    del fill
    zones = None
    del c
    gc.collect()
    main_roads.join(g, si, log=log)
    english = search.name_language(ctx.raw("auz.stt"))
    g.seg_signs = {s: exit_signs.encode(sign, english) for s, sign in g.seg_signs.items()}
    stage("ranks")
    rank = layers.node_ranks(g, si)
    for n in range(g.n_nodes):
        g.node_info[n] = graph.shared({**g.node_info[n], "rank": rank[n]})
    del rank
    log(f"graph: {dict(st)}")

    stage("boundaries")
    areas, places = ctx.localities()
    log(f"boundaries: {len(areas):,} areas, {len(places):,} place points")
    factory = {"stt": ctx.raw("auz.stt"), "cny": ctx.raw("auz.cny"), "cal": ctx.raw("au.cal"),
               "cat": ctx.raw("au.cat"), "ct_root": search.root_key(ctx.raw("auz.ct"))}
    for k, fn in (("str_header", "auz.str"), ("cty_header", "auz.cty"), ("rd_header", "auz.rd"),
                  ("rt_header", "auz.rt"), ("rl_header", "auz.rl"), ("cl_header", "auz.cl"),
                  ("ct_header", "auz.ct")):
        factory[k] = ctx.raw(fn)[:0x5E]
    factory["sign_codes"] = osm_names.sign_codes(ctx.raw("auz.rd"), ctx.raw("auz.str"))
    addr = osm_addr.merge(a for _, a in ctx.per_country("addr1"))
    log(f"addresses: {len(addr):,} house numbers on {len(addr.names):,} street names")
    if ctx.gnaf_wanted():
        gn = load_cache(ctx.cache(GNAF, countries.AU))
        cst = collections.Counter()
        addr = gov_addr.combine(addr, gn, cst)
        log(f"G-NAF: {len(gn):,} house numbers; {cst['g-naf: added']:,} added, "
            f"{cst['g-naf: already in OSM']:,} already in OSM")
        del gn
    if ctx.nz_addresses and ctx.has("NZ"):
        ln = gov_nz.read_addresses(ctx.nz_addresses, ctx.region)
        cst = collections.Counter()
        addr = gov_addr.combine(addr, ln, cst)
        log(f"LINZ: {len(ln):,} house numbers; {cst['g-naf: added']:,} added, "
            f"{cst['g-naf: already in OSM']:,} already in OSM")
        del ln
    save_cache(os.path.join(ctx.out, POI_STREETS_FILE), _poi_streets(ctx, g, si, addr))
    # POIs only need the road map's extent: within 10 km of it (card_check's rule), so
    # tramping huts deep in Fiordland, beyond every map parcel, stay out
    m, region = 10000, ctx.region
    xs = [p[0] for p in g.node_xy]
    ys = [p[1] for p in g.node_xy]
    q.put(("poi_box", (max(region[0], min(xs) - m), max(region[1], min(ys) - m),
                       min(region[2], max(xs) + m), min(region[3], max(ys) + m))))
    del xs, ys
    stage("names")
    tables, nst = osm_names.build(g, g.seg_label, areas, factory, places=places, addresses=addr,
                                  roundabouts=osm_import.roundabouts(g, si))
    del addr
    log(f"names/search: {dict(nst)}")
    g.seg_label = None
    del areas, places
    tpl = ctx.raw("auz.si")[:0x5E]
    tables["auz.si"] = build_header(tpl, len(si), 0x5E + 4 * len(si)) + struct.pack(f"<{len(si)}I", *si)
    for name, blob in tables.items():
        ctx.write(name, blob)
    if ctx.lookups:
        sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tests"))
        from osm_names_region import lookup
        lk = ctx.lookups
        for i in range(0, len(lk), 2):
            for cat, _ in enumerate(search.parse_trees(tables["auz.ct"])):     # every country's city tree
                r = lookup(tables, lk[i], lk[i + 1], cat)
                if isinstance(r, tuple):
                    break
            log("  lookup " + (r[0] if isinstance(r, tuple) else r))
    del tables

    stage("layers")
    data = tiler.tile(g, 0, open(os.path.join(ctx.db, "auz.mp0"), "rb").read(0x5E))
    ctx.write("auz.mp0", data)
    log(f"mp0: {len(data):,} bytes, {mapfile.MapFile(data).pcl_cnt:,} parcels")
    del data
    for k in (1, 2, 3, 4):
        stage(f"mg{k}")
        gk = layers.derive(g, k, si)
        dk = tiler.tile(gk, k, open(os.path.join(ctx.db, f"auz.mg{k}"), "rb").read(0x5E))
        ctx.write(f"auz.mg{k}", dk)
        log(f"mg{k}: {gk.n_segs:,} segments, {len(dk):,} bytes")
        del gk, dk


CAMERAS_FILE = "cameras.pickle"
CAMERAS_REPORT = "cameras_report.json"


POI_STREETS_FILE = "poi_streets.pickle"


def _read_pois(ctx):
    """Every country's points of interest, always in the same order: _poi_streets goes by it."""
    pois = []
    for cn, part in ctx.per_country("pois3"):
        for cat, x, y, tags in part:
            tags[osm_poi.COUNTRY_TAG] = cn.catalog
            pois.append((cat, x, y, tags))
    return pois


def _poi_streets(ctx, g, si, addr):
    """{number of a point of interest: street} for those OSM has no street for (place_streets.py)."""
    places = {i: (x, y) for i, (cat, x, y, tags) in enumerate(_read_pois(ctx)) if "addr:street" not in tags and cat != osm_poi.CITY_CENTRE}
    found = place_streets.find(places, osm_names.streets(g, si), addr)
    log(f"points of interest: a street found for {len(found):,} of the {len(places):,} without one")
    return found


def _place_cameras(ctx, c):
    """Speed cameras (cameras.py) for the POI stage, while the roads are still loaded:
    each camera is snapped onto its road for heading and speed limit."""
    if not ctx.speed_cameras:
        save_cache(os.path.join(ctx.out, CAMERAS_FILE), [])
        log("speed cameras: left off the card")
        return
    areas = []
    for cn, a in ctx.per_country("boundaries4"):
        areas += [x for x in a if x.level == 4]
    st_idx = osm_names.AreaIndex(areas, cell=50000)
    osm = {cn.code: cams for cn, cams in ctx.per_country("cams1")}
    cams, report = cameras.place(c.ways, osm, ctx.gov_cameras, st_idx, [cn.code for cn, _ in ctx.countries()],
                                 ctx.region)
    del areas, st_idx
    save_cache(os.path.join(ctx.out, CAMERAS_FILE), cams)
    with open(os.path.join(ctx.out, CAMERAS_REPORT), "w", encoding="utf-8") as f:
        json.dump(report, f, indent=1)
    log("speed cameras: " + ", ".join(f"{s['code']} {s['cameras']} ({s['source']})" for s in report["states"])
        + f"; OSM cameras replaced by official lists: {report['osm_dropped']}")


ALERTS_FILE = "alerts.pickle"
ALERTS_REPORT = "alerts_report.json"


def _place_alerts(ctx, c):
    """School zones and level crossings (alerts.py) for the POI stage, placed on the roads."""
    if not ctx.road_alerts:
        save_cache(os.path.join(ctx.out, ALERTS_FILE), [])
        log("road alerts: left off the card")
        return
    areas = []
    for cn, a in ctx.per_country("boundaries4"):
        areas += [x for x in a if x.level == 4]
    st_idx = osm_names.AreaIndex(areas, cell=50000)
    osm = {cn.code: r for cn, r in ctx.per_country("alerts2")}
    out, report = alerts.place(c.ways, osm, ctx.alert_lists, st_idx, [cn.code for cn, _ in ctx.countries()],
                               ctx.region)
    save_cache(os.path.join(ctx.out, ALERTS_FILE), out)
    with open(os.path.join(ctx.out, ALERTS_REPORT), "w", encoding="utf-8") as f:
        json.dump(report, f, indent=1)
    n = collections.Counter(a["cat"] for a in out)
    log(f"road alerts: {n['school_zone']:,} school zones, {n['school_point']:,} school zone entries, "
        f"{n['railway']:,} level crossing approaches; {report['stats']}")


def _fea_stage(ctx, stage, q):
    """Background map (auz.fea): water, parks, land use, coast and the overview roads."""
    stage("fea_read")
    road_lines, seen = [], set()
    for cn, _ in ctx.countries():      # catalog order, first extract wins: as osm_import.merge
        oc = _overview_cache(ctx.cache("roads5", cn))
        roads_cache = ctx.cache("roads5", cn)
        lines = cached(oc, lambda p=roads_cache: _road_lines(load_cache(p), with_ids=True))
        for item in lines:
            if item[0] not in seen:
                seen.add(item[0])
                road_lines.append(item[1:])
        lines = None
    seen = None
    fc = osm_fea.Collected()
    for cn, part in ctx.per_country("fea2"):
        fc.areas += part.areas
        fc.lines += part.lines
        fc.coast += part.coast
        fc.places += part.places
    log(f"background: {len(fc.areas):,} areas, {len(fc.lines):,} lines, {len(fc.coast):,} coastline ways")

    def level_done(k):
        log(f"  fea level {k} done")
        stage(f"fea{k + 1}" if k < 4 else "fea_pack")

    stage("fea0")
    english = search.name_language(ctx.raw("auz.stt"))
    fea, fst = osm_fea.build(fc, open(os.path.join(ctx.db, "auz.fea"), "rb").read(), ctx.region, english, road_lines,
                             progress=level_done, workers=ctx.plan.fea_workers)
    ctx.write("auz.fea", fea)
    log(f"fea: {len(fea):,} bytes; dropped for size: {sum(v for k, v in fst.items() if 'dropped' in k):,}")


def _pois_stage(ctx, stage, q):
    """Points of interest database (edb/POI/aunz_sql.db3)."""
    stage("pois_read")
    pois = _read_pois(ctx)
    areas, places = ctx.localities()
    stage("pois")
    db = ctx.db
    poi_path = os.path.join(ctx.out, "edb", "POI", "aunz_sql.db3")
    cams = load_cache(os.path.join(ctx.out, CAMERAS_FILE))
    al = load_cache(os.path.join(ctx.out, ALERTS_FILE))
    streets = load_cache(os.path.join(ctx.out, POI_STREETS_FILE))
    pst = osm_poi.build(pois, os.path.join(db, "..", "edb", "POI", "aunz_sql.db3"), poi_path, areas,
                        ctx.poi_box, places=places, cameras=cams, alerts=al, streets=streets)
    log(f"POIs: {pst['pois']:,} written ({len(pois):,} read from OSM), {pst.get('cameras', 0):,} camera POIs, "
        f"{pst.get('school_zone', 0):,} school zones, {pst.get('school_point', 0):,} school zone entries, "
        f"{pst.get('railway', 0):,} level crossing approaches")


def _run(pbf, db, out, bbox, lookups, stage, region, plan, speed_zones=(), gov_cameras=(), addresses=None,
         alert_lists=(), nz_addresses=None, nz_suburbs=None, speed_cameras=True, road_alerts=True):
    import multiprocessing as mp
    inputs = inputs_of(pbf)
    log("countries: " + ", ".join(f"{c.title} ({os.path.basename(p)})" for c, p in inputs))
    ctx = _Ctx(inputs, db, out, region, plan, lookups, speed_zones, gov_cameras, addresses, alert_lists,
               nz_addresses, nz_suburbs, speed_cameras, road_alerts)

    q = None
    order = {s: i for i, s in enumerate(STAGES)}
    started, forwarded = set(), [-1]

    def forward(name):
        """Pass progress to the app in STAGES order, even when stages overlap."""
        started.add(name)
        while forwarded[0] + 1 < len(STAGES) and STAGES[forwarded[0] + 1] in started:
            forwarded[0] += 1
            stage(STAGES[forwarded[0]])
        if name not in order:
            stage(name)          # finer memory-profile steps (ranks, mg1, ...)

    # 0. OSM reads, each in a worker process of its own: one at a time on a small PC
    # (node locations in a file on disk), several at once on a big one
    forward("roads")
    jobs = [(name, cn.code, p, region, ctx.cache(name, cn), plan.node_index(out, f"nodes_{name}_{cn.code}"))
            for name in READS for cn, p in inputs if not cache_ok(ctx.cache(name, cn))]
    if ctx.gnaf_wanted() and not cache_ok(ctx.cache(GNAF, countries.AU)):
        jobs.append((GNAF, "AU", addresses, region, ctx.cache(GNAF, countries.AU), "flex_mem"))
    if jobs:
        import concurrent.futures as cf
        # biggest first: Australia before New Zealand, roads and background before the rest
        jobs.sort(key=lambda j: (j[1] != "AU", j[0] not in ("roads5", "fea2")))
        n = min(plan.read_workers, len(jobs))
        log(f"reading OSM: {len(jobs)} reads, {n} at a time")
        try:
            with cf.ProcessPoolExecutor(max_workers=n, max_tasks_per_child=1) as ex:
                futs = {ex.submit(_read_job, j): j for j in jobs}
                for fut in cf.as_completed(futs):
                    name, code, secs, peak = fut.result()
                    log(f"  read {name} {code}: {secs:.0f}s, worker peak {memory.gb(peak)}")
        finally:
            for j in jobs:       # index files a worker couldn't delete itself
                idx = _index_file(j[5])
                if idx and os.path.exists(idx) and not _remove(idx):
                    log(f"  could not delete {idx}")

    # 1-3. stage processes. Low plan: one after another. High plan: the background map
    # runs alongside the roads stage, and the POIs start once the road map's extent is known.
    q = mp.get_context("spawn").Queue()
    procs, peaks = {}, {}

    def start(label, fn):
        p = mp.get_context("spawn").Process(target=_stage_main, args=(fn, label, ctx, q), name=label)
        p.start()
        procs[label] = p
        log(f"stage {label}: started")

    def wait(labels):
        """Handle queue messages until every stage in labels is done."""
        pending = set(labels)
        silent = collections.Counter()  # empty polls since a stage exited cleanly without "done"
        while pending:
            try:
                msg = q.get(timeout=5)
            except queue.Empty:     # check for a stage that died without a word
                for lb in list(pending):
                    code = procs[lb].exitcode
                    if code not in (0, None):
                        raise RuntimeError(f"stage {lb} ended with exit code {code} (out of memory?)")
                    if code == 0:
                        # its "done" may still be in flight on the first empty poll; not on the second
                        silent[lb] += 1
                        if silent[lb] >= 2:
                            raise RuntimeError(f"stage {lb} exited without reporting that it finished")
                continue
            kind = msg[0]
            if kind == "stage":
                forward(msg[1])
            elif kind == "poi_box":
                ctx.poi_box = msg[1]
                if plan.mode == "high" and "pois" not in procs:
                    start("pois", _pois_stage)
                    pending.add("pois")
            elif kind == "peaks":
                peaks[msg[1]] = msg[2]
            elif kind == "done":
                pending.discard(msg[1])
                procs[msg[1]].join()
                log(f"stage {msg[1]}: done, peak {memory.gb(max(peaks.get(msg[1], {0: 0}).values()))}")
            elif kind == "damaged":
                raise DamagedTable(msg[2])
            elif kind == "error":
                raise RuntimeError(f"stage {msg[1]} failed:\n{msg[2]}")

    try:
        if plan.mode == "high":
            start("roads", _roads_stage)
            start("fea", _fea_stage)
            wait(["roads", "fea"])
            if "pois" in procs and procs["pois"].is_alive():
                wait(["pois"])
        else:
            start("roads", _roads_stage)
            wait(["roads"])
            start("fea", _fea_stage)
            wait(["fea"])
            start("pois", _pois_stage)
            wait(["pois"])
    finally:
        for p in procs.values():
            if p.is_alive():
                p.terminate()
    for label, pk in peaks.items():
        log(f"stage {label} peak memory per step: " + ", ".join(f"{k} {memory.gb(v)}" for k, v in pk.items()))

    # 4. the tables are on disk already; check the routing layer's framing
    forward("write")
    written = sorted(os.listdir(os.path.join(out, "db")))
    log(f"wrote {len(written)} tables to {os.path.join(out, 'db')}: {written}")
    forward("checks")
    m = mapfile.MapFile(open(os.path.join(out, "db", "auz.mp0"), "rb").read())
    bad = 0
    for i in range(m.pcl_cnt):
        p = mapfile.Parcel(m.parcel(i))
        P = p.positions()
        ns = p.nodes()
        p.segments()
        bad += not (p._node_end == p.offs["seg"][0] and p._seg_end == p.offs["attr"][0] and len(P) == len(ns))
    log(f"mp0 framing: {m.pcl_cnt - bad:,} ok, {bad} bad")
    return written


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("pbf")
    ap.add_argument("db")
    ap.add_argument("out")
    ap.add_argument("--extract", action="append", default=[], help="another country: NZ=<extract.osm.pbf>")
    ap.add_argument("--bbox", nargs=4, type=float)
    ap.add_argument("--lookup", nargs="*", default=[])
    ap.add_argument("--memory", choices=("auto", "low", "high"), default=None,
                    help="memory plan (default: decide from free RAM)")
    ap.add_argument("--speed-zones", action="append", default=[],
                    help="government speed zones (.geojson or prepared .bin) for roads OSM has no limit for")
    ap.add_argument("--gov-cameras", action="append", default=[],
                    help="a government camera list (gov_cameras.py STATE.json); other states use OSM's")
    ap.add_argument("--addresses", help="G-NAF zip: house numbers for streets OSM has none on")
    ap.add_argument("--alerts", action="append", default=[],
                    help="an official school zone / level crossing list (alerts.py); OSM elsewhere")
    ap.add_argument("--nz-addresses", help="LINZ addresses (gov_nz.py addresses.csv.gz)")
    ap.add_argument("--nz-suburbs", help="LINZ suburbs and localities (gov_nz.py suburbs.json.gz)")
    a = ap.parse_args()
    bb = tuple(round(v * 1e5) for v in a.bbox) if a.bbox else None
    run([a.pbf] + a.extract, a.db, a.out, bb, a.lookup, memory_mode=a.memory, speed_zones=a.speed_zones,
        gov_cameras=a.gov_cameras, addresses=a.addresses, alert_lists=a.alerts, nz_addresses=a.nz_addresses,
        nz_suburbs=a.nz_suburbs)
