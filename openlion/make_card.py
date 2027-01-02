"""OSM extract + factory card copy -> a finished, checked navigation/ folder.

The one command the Windows app runs to build maps:

  python -m openlion.make_card <extract.osm.pbf> <factory navigation/> <work dir> <out navigation/>
         [--extract NZ=<extract.osm.pbf> ...] [--addresses <G-NAF zip>] [--manifest <manifest.tsv>]
         [--voice-pack <pack.zip>] [--gov-data <dir>] [--repair-map-program]
         [--no-speed-cameras] [--no-road-alerts]
         [--bbox lon0 lat0 lon1 lat1] [--json]

The first extract may name its country (AU=..., NZ=...); a bare path is Australia.
Add --extract for each further country. Countries left out get no cities on the card.

1. openlion.pipeline builds every map table and the POI database in <work dir>
   (slow OSM reads are cached there and reused while the extract is unchanged).
2. openlion.build copies the factory folder with the new tables into <out>.partial,
   verifying every untouched file. With --voice-pack, the pack's clips and longer
   phrases go into voices/en_GB (openlion.voicepack, docs/26_voice_packs.md). With
   --repair-map-program, a MY13 card's dbal_dll.dll files are repaired (openlion.dll_repair).
3. tests/card_check.py checks the result (against --manifest: the user's own copy).
4. <out>.partial is renamed to <out>. <out> must not exist yet.

With --json, prints one JSON object per line, mixed with plain log lines:
  {"event": "start", "stages": [{"id": ..., "label": ..., "weight": seconds}, ...]}
  {"event": "stage", "stage": id}
  {"event": "cameras", "final": bool, "states": [{"code", "name", "source": "gov"/"osm", "provider",
   "fetched", "cameras", "download": "ok"/"failed"/null}]}   (with --cameras: once before the build
   with the sources, once after it with the counts)
  {"event": "gov_data", "final": bool, "sources": [{"id", "name", "provider", "download": "ok"/"failed"/
   "cached"/null, "fetched", "count"}]}  (with --gov-data: once before the build, once after it)
  {"event": "alerts", "states": [{"code", "name", "school_zones": {...}, "crossings": {...}}]}
  (no "cameras" events with --no-speed-cameras, no "alerts" event with --no-road-alerts)
  {"event": "result", "ok": bool, "card": path, "bytes": n, "files": n, "replaced": n,
   "stage": failed stage, "error": ..., "error_type": ..., "traceback": ...}
"""
import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import time

if not __package__:
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from openlion import alerts, build, cameras, dll_repair, gov_cameras, gov_nz, pipeline, voicepack  # noqa: E402
from openlion.common import DamagedTable  # noqa: E402
from openlion.compat import error_name, safe_traceback  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CARD_CHECK = os.path.join(ROOT, "tests", "card_check.py")

# (stage, label, rough seconds for all of Australia on a fast PC with nothing cached;
#  scaled by the total extract size for other countries)
STAGES = [
    ("roads", "Reading roads", 240),
    ("graph", "Building the road network", 130),
    ("boundaries", "Reading suburbs, towns and postcodes", 150),
    ("names", "Street names, house numbers and address search", 500),
    ("layers", "Routing layers", 160),
    ("fea_read", "Reading water, parks and land use", 300),
    ("fea0", "Drawing the background map (level 1 of 5)", 760),
    ("fea1", "Drawing the background map (level 2 of 5)", 475),
    ("fea2", "Drawing the background map (level 3 of 5)", 200),
    ("fea3", "Drawing the background map (level 4 of 5)", 110),
    ("fea4", "Drawing the background map (level 5 of 5)", 20),
    ("fea_pack", "Packing the background map", 50),
    ("pois_read", "Reading points of interest", 180),
    ("pois", "Building points of interest", 815),
    ("write", "Writing map tables", 20),
    ("card", "Assembling the card", 90),
    ("check", "Checking the new card", 120),
]
assert [s for s, _, _ in STAGES][:len(pipeline.STAGES)] == list(pipeline.STAGES)

CACHE_KEY = "cache_key.json"


def engine_release():
    """The release a packaged engine was built as ("1.6.1+<commit>"), stamped into
    openlion/_release.py by packaging/build-release.ps1 and build-mac.sh; None when
    running from a source checkout."""
    try:
        from ._release import RELEASE
    except ImportError:
        return None
    return RELEASE or None
AU_EXTRACT_BYTES = 972_670_217    # the extract the stage times were measured with


class Failed(Exception):
    pass


class Out:
    def __init__(self, as_json):
        self.as_json = as_json
        self.stage = None

    def emit(self, event, **kw):
        if self.as_json:
            print(json.dumps({"event": event, **kw}), flush=True)

    def start_stage(self, name):
        self.stage = name
        if self.as_json:
            self.emit("stage", stage=name)
        else:
            print(f"== {dict((s, l) for s, l, _ in STAGES)[name]}", flush=True)


def fingerprint(path, size, span=1 << 20):
    """SHA-256 of an extract's first and last MB: catches a replaced file that kept its
    size and time, without reading a multi-GB extract on every build."""
    h = hashlib.sha256()
    with open(path, "rb") as f:
        h.update(f.read(span))
        f.seek(max(0, size - span))
        h.update(f.read(span))
    return h.hexdigest()


def reset_cache(inputs, work, bbox, addresses=None):
    """The pipeline caches OSM reads as pickles in work/. Throw them away when an extract,
    the set of countries or the area changes, so a new download is never mixed with an old one.
    A packaged engine also keys them on its release: another version, older or newer, may read
    differently or pickle different classes, so it always reads again (1.4 run after 1.6 crashed
    loading 1.6's boundaries). A source checkout keeps its cache across code edits."""
    key = {"extracts": [], "bbox": list(bbox) if bbox else None}
    release = engine_release()
    if release:
        key["engine"] = release
    if addresses:          # a new G-NAF release must not reuse the old one's read
        st = os.stat(addresses)
        key["addresses"] = {"size": st.st_size, "mtime": int(st.st_mtime),
                            "sha256_ends": fingerprint(addresses, st.st_size)}
    for country, path in inputs:
        st = os.stat(path)
        key["extracts"].append({"country": country.code, "size": st.st_size, "mtime": int(st.st_mtime),
                                "sha256_ends": fingerprint(path, st.st_size)})
    path = os.path.join(work, CACHE_KEY)
    try:
        with open(path, encoding="utf-8") as f:
            old = json.load(f)
    except (OSError, ValueError):
        old = None
    current = tuple(f"{name}_" for name in pipeline.CACHES)
    for fn in os.listdir(work):
        stale = old != key or not fn.startswith(current)   # changed input, or an old cache format
        if fn.endswith((".pickle", ".pickle.tmp", ".pickle.sha256", ".pickle.sha256.tmp", ".idx")) and stale:
            os.remove(os.path.join(work, fn))
    if old != key:
        with open(path, "w", encoding="utf-8") as f:
            json.dump(key, f)
    return old == key


def folder_size(path):
    n = b = 0
    for dp, _, fs in os.walk(path):
        for f in fs:
            n += 1
            b += os.path.getsize(os.path.join(dp, f))
    return n, b


def camera_states(inputs, files, fetched):
    """Per-state camera sources for the app, before the build has counted anything."""
    gov = {}
    for p in files:
        d = gov_cameras.load(p)
        gov[d["state"]] = d
    codes = [c.code for c, _ in inputs]
    out = []
    for s in [s for s in cameras.AU_STATES if "AU" in codes] + (["NZ"] if "NZ" in codes else []):
        g = gov.get(s)
        dl = fetched.get(s)
        out.append({"code": s, "name": cameras.NAMES[s], "source": "gov" if g else "osm",
                    "provider": g["provider"] if g else "OpenStreetMap contributors (ODbL)",
                    "fetched": g["fetched"] if g else None, "cameras": None,
                    "download": None if dl is None else "ok" if dl["ok"] else "failed"})
    return out


def gov_data_sources(gov_dir, inputs, fetched, road_alerts=True):
    """What the --gov-data folder holds for this build, for the app (event "gov_data")."""
    codes = {cn.code for cn, _ in inputs}
    out = []
    for (state, kind), src in alerts.SOURCES.items():
        if "AU" not in codes or not road_alerts:
            continue
        path = alerts.path_of(gov_dir, state, kind)
        d = alerts.load(path) if os.path.isfile(path) else None
        f = fetched.get(f"{state} {kind}")
        out.append({"id": f"{state}_{kind}", "name": src["name"], "provider": src["provider"],
                    "download": None if f is None else "ok" if f["ok"] else "failed",
                    "fetched": d["fetched"] if d else None, "count": len(d["items"]) if d else None})
    if "NZ" in codes:
        for name, path, title in (("addresses", gov_nz.addresses_path(gov_dir), "New Zealand addresses"),
                                  ("suburbs", gov_nz.suburbs_path(gov_dir), "New Zealand suburbs and localities")):
            m = gov_nz.meta(path) if os.path.isfile(path) else None
            f = fetched.get(f"linz {name}")
            dl = None if f is None else "failed" if not f["ok"] else "cached" if f["fetched"] != fetched.get("today") \
                else "ok"
            out.append({"id": f"NZ_{name}", "name": title, "provider": gov_nz.PROVIDER, "download": dl,
                        "fetched": m["fetched"] if m else None, "count": m.get(name) if m else None})
    return out


def run(pbf, factory, work, out, manifest=None, bbox=None, as_json=False, memory_mode=None, speed_zones=(),
        camera_dir=None, camera_download=True, addresses=None, voice_pack=None, gov_dir=None, gov_download=True,
        repair_map_program=False, speed_cameras=True, road_alerts=True):
    """pbf: one Australian extract, or a list of "NZ=path" / (Country, path) (pipeline.inputs_of).
    memory_mode: "low" / "high" / None (decide from free RAM, see resources.py).
    camera_dir: folder for the government camera lists (gov_cameras.py); they're downloaded
    there first unless camera_download is False, and the last good copy is used when a
    download fails. None: OSM cameras everywhere.
    voice_pack: a voice pack zip to install into voices/en_GB, or None for the factory voice.
    gov_dir: folder for the other official lists: school zones and level crossings
    (alerts.py) and, for New Zealand, LINZ addresses and suburbs (gov_nz.py). Downloaded
    there first unless gov_download is False; the last good copy is used when a download
    fails. None: OSM school zones and crossings, OSM-only NZ addresses and places.
    repair_map_program: experimental repair of the MY13 card's map program (dll_repair.py).
    speed_cameras / road_alerts: False leaves the speed cameras, or the school zones and level
    crossings, off the card and doesn't download their lists."""
    o = Out(as_json)
    inputs = pipeline.inputs_of(pbf)
    total = sum(os.path.getsize(p) for _, p in inputs if os.path.isfile(p))
    scale = max(0.05, total / AU_EXTRACT_BYTES)
    o.emit("start", stages=[{"id": s, "label": l, "weight": w if s in ("card", "check") else round(w * scale)}
                            for s, l, w in STAGES])
    partial = out.rstrip("\\/") + ".partial"
    try:
        db = os.path.join(factory, "db_aunz", "db")
        for _, p in inputs:
            if not os.path.isfile(p):
                raise Failed(f"OSM extract not found: {p}")
        if not os.path.isdir(db):
            raise Failed(f"no db_aunz/db folder in the factory copy: {factory}")
        if os.path.exists(out):
            raise Failed(f"output folder already exists: {out}")
        os.makedirs(work, exist_ok=True)
        if addresses and not os.path.isfile(addresses):
            raise Failed(f"G-NAF file not found: {addresses}")
        voice = None
        if voice_pack:      # check it now, not after an hour of map building
            pack = voicepack.load(voice_pack)
            v_rep, v_add, v_sum = voicepack.install(factory, pack)
            voice = (v_rep, v_add)
            print(f"voice pack {pack.name}: {v_sum['replaced_clips']} clips replaced, {v_sum['new_clips']} added, "
                  f"{v_sum['new_phrases']} longer phrases", flush=True)
        repairs = None
        if repair_map_program:      # also before the maps: it refuses any card but the one it's for
            repairs = dll_repair.install(factory)
            print(f"map program repair (experimental): {', '.join(repairs)}", flush=True)
        if reset_cache(inputs, work, bbox, addresses):
            print("reusing cached OSM reads from an earlier run", flush=True)

        cam_files, fetched = [], {}
        if camera_dir and speed_cameras:
            if camera_download:
                fetched = gov_cameras.fetch(camera_dir, log=lambda m: print(m, flush=True))
            cam_files = gov_cameras.available(camera_dir)
            o.emit("cameras", final=False, states=camera_states(inputs, cam_files, fetched))

        alert_files, nz_addr, nz_sub, gfetched = [], None, None, {}
        if gov_dir:
            log = lambda m: print(m, flush=True)  # noqa: E731
            if gov_download:
                import datetime
                gfetched["today"] = datetime.date.today().isoformat()
                if road_alerts and any(cn.code == "AU" for cn, _ in inputs):
                    gfetched.update(alerts.fetch(gov_dir, log=log))
                if any(cn.code == "NZ" for cn, _ in inputs):
                    gfetched.update({f"linz {k}": v for k, v in gov_nz.fetch(gov_dir, log=log).items()})
            # each country's lists only when that country is on the card: Australia's school zones and
            # crossings, New Zealand's LINZ addresses and suburbs
            has_au = any(cn.code == "AU" for cn, _ in inputs)
            has_nz = any(cn.code == "NZ" for cn, _ in inputs)
            alert_files = alerts.available(gov_dir) if has_au and road_alerts else []
            nz_addr = gov_nz.addresses_path(gov_dir) if has_nz and os.path.isfile(gov_nz.addresses_path(gov_dir)) else None
            nz_sub = gov_nz.suburbs_path(gov_dir) if has_nz and os.path.isfile(gov_nz.suburbs_path(gov_dir)) else None
            o.emit("gov_data", final=False, sources=gov_data_sources(gov_dir, inputs, gfetched, road_alerts))

        pipeline.run(inputs, db, work, bbox, stage=o.start_stage, memory_mode=memory_mode,
                     speed_zones=speed_zones, gov_cameras=cam_files, addresses=addresses,
                     alert_lists=alert_files, nz_addresses=nz_addr, nz_suburbs=nz_sub,
                     speed_cameras=speed_cameras, road_alerts=road_alerts)
        ra = os.path.join(work, pipeline.ALERTS_REPORT)
        if road_alerts and os.path.isfile(ra):
            with open(ra, encoding="utf-8") as f:
                o.emit("alerts", states=json.load(f)["states"])
        rp = os.path.join(work, pipeline.CAMERAS_REPORT)
        if speed_cameras and os.path.isfile(rp):
            with open(rp, encoding="utf-8") as f:
                states = json.load(f)["states"]
            for st in states:
                dl = fetched.get(st["code"])
                st["download"] = None if dl is None else "ok" if dl["ok"] else "failed"
            o.emit("cameras", final=True, states=states)

        o.start_stage("card")
        if os.path.exists(partial):
            shutil.rmtree(partial)
        poi = os.path.join(work, "edb", "POI", "aunz_sql.db3")
        if not os.path.isfile(poi):     # the card would keep the factory's places without a word
            raise Failed("the new points of interest weren't made")
        reps = build.table_replacements(factory, os.path.join(work, "db"), poi)
        rep = build.build(factory, partial, reps, voice, repairs)
        print(f"copied {rep['copied']} files unchanged, replaced {len(rep['replaced'])}"
              f"{', added ' + str(len(rep['added'])) if rep['added'] else ''}", flush=True)
        if rep["verify_failed"]:
            raise Failed(f"{len(rep['verify_failed'])} copied files don't match the factory copy: "
                         f"{rep['verify_failed'][:5]}")
        bad = build.check_headers(factory, partial, rep["replaced"])
        if bad:
            raise Failed("new map tables lost their factory header stamps: " + "; ".join(bad[:5]))

        o.start_stage("check")
        cmd = [sys.executable, "-X", "utf8", "-u", CARD_CHECK, partial, factory]
        if manifest:
            cmd += ["--manifest", manifest]
        if bbox:
            cmd.append("--skip-lookups")
        if voice_pack:
            cmd += ["--voice-pack", voice_pack]
        if repair_map_program:
            cmd.append("--repaired-map-program")
        p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                             encoding="utf-8", errors="replace")
        last = ""
        for line in p.stdout:
            line = line.rstrip("\n")
            print("  " + line, flush=True)
            last = line or last
        if p.wait() != 0:
            raise Failed(f"the finished card failed its check ({last.strip()})")

        os.replace(partial, out)
        files, size = folder_size(out)
        o.emit("result", ok=True, card=out, files=files, bytes=size, replaced=len(rep["replaced"]))
        if not as_json:
            print(f"done: {out} ({files} files, {size / 1e6:.0f} MB)")
        return 0
    except Exception as e:  # report every failure as a result line, the app shows it
        if os.path.exists(partial):
            shutil.rmtree(partial, ignore_errors=True)
        friendly = isinstance(e, (Failed, DamagedTable, voicepack.VoicePackError, dll_repair.RepairError))
        if isinstance(e, DamagedTable):
            msg = f"a map table in the factory card copy looks damaged ({e}). Copy the factory card again."
        elif isinstance(e, voicepack.VoicePackError):
            msg = "voice pack: " + str(e)
        elif isinstance(e, dll_repair.RepairError):
            msg = "map program repair: " + str(e)
        elif isinstance(e, Failed):
            msg = str(e)
        else:
            msg = "the PC ran out of memory" if isinstance(e, MemoryError) else f"{error_name(e)}: {e}"
        o.emit("result", ok=False, stage=o.stage, error=msg, error_type=error_name(e),
               traceback=None if friendly else safe_traceback())
        if not as_json:
            print(f"FAILED {'during ' + o.stage if o.stage else 'before starting'}: {msg}", file=sys.stderr)
            if not friendly:
                print(safe_traceback(), file=sys.stderr)
        return 1


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("pbf", help="OSM extract; AU=<path> or NZ=<path> (a bare path is Australia)")
    ap.add_argument("factory", help="navigation/ folder of the factory card copy")
    ap.add_argument("work", help="working folder (cached OSM reads, new tables)")
    ap.add_argument("out", help="navigation/ folder to create")
    ap.add_argument("--manifest", help="manifest.tsv of the factory copy (default: the CD_7606 reference)")
    ap.add_argument("--bbox", nargs=4, type=float, help="build only this area (lon0 lat0 lon1 lat1), for testing")
    ap.add_argument("--extract", action="append", default=[], help="another country: NZ=<extract.osm.pbf>")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--speed-zones", action="append", default=[],
                    help="government speed zones (.geojson or prepared .bin) for roads OSM has no limit for")
    ap.add_argument("--addresses", help="G-NAF zip (data.gov.au): house numbers for streets OSM has none on")
    ap.add_argument("--memory", choices=("auto", "low", "high"), default=None,
                    help="memory plan (default: decide from free RAM)")
    ap.add_argument("--cameras", metavar="DIR",
                    help="folder for government speed camera lists: downloaded there, then used "
                         "(OSM cameras for every other state). Without it: OSM cameras everywhere")
    ap.add_argument("--no-camera-download", action="store_true",
                    help="use the camera lists already in --cameras without downloading")
    ap.add_argument("--gov-data", metavar="DIR",
                    help="folder for official school zone and level crossing lists and New Zealand's LINZ "
                         "addresses and suburbs, downloaded there first (OSM where there's no list)")
    ap.add_argument("--no-gov-download", action="store_true",
                    help="use the lists already in --gov-data without downloading")
    ap.add_argument("--voice-pack", metavar="ZIP",
                    help="install this voice pack into voices/en_GB (default: keep the factory voice)")
    ap.add_argument("--repair-map-program", action="store_true",
                    help="experimental, MY13 cards only: repair the memory leak in the new card's dbal_dll.dll "
                         "(default: keep the factory's)")
    ap.add_argument("--no-speed-cameras", action="store_true", help="leave speed cameras off the card")
    ap.add_argument("--no-road-alerts", action="store_true",
                    help="leave school zones and level crossings off the card")
    a = ap.parse_args()
    bb = tuple(round(v * 1e5) for v in a.bbox) if a.bbox else None
    t0 = time.time()
    code = run([a.pbf] + a.extract, a.factory, a.work, a.out, a.manifest, bb, a.json, a.memory,
               a.speed_zones, a.cameras, not a.no_camera_download, a.addresses, a.voice_pack,
               a.gov_data, not a.no_gov_download, a.repair_map_program,
               not a.no_speed_cameras, not a.no_road_alerts)
    if not a.json:
        print(f"{time.time() - t0:.0f}s")
    sys.exit(code)
