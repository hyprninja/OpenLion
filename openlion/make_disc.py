"""OSM extract + the owner's VDO map disc -> a finished, checked disc image for a VY/VZ Commodore.

The one command the app runs to build a disc:

  python -m openlion.make_disc <extract.osm.pbf> <factory image> <work dir> <out.iso>
         [--addresses <G-NAF zip>] [--memory auto|low|high] [--states VIC,TAS] [--json]

The factory image can be of any kind carin_image reads. It is never written to, and out.iso must not exist yet.

1. carin_disc checks the factory image. A disc OpenLion can't build from stops here.
2. The OSM reads the disc needs are made, or taken from <work dir>: they are the iQ build's own (pipeline.READS), so
   either build can use what the other has read while the extract is unchanged.
3. carin_build makes the new map, in a process of its own.
4. The new disc is put together and checked as a whole: everything VDO signed is as it was and the signature fits, every
   other file is as it was, New Zealand is as it was on V19, everything in the map leads where it should.
5. It is written as <out.iso>.partial, read back, and renamed to <out.iso>. Nothing else ever has that name.

The same factory image and downloads always give the same image, byte for byte.

With --json, prints one JSON object per line, mixed with plain log lines:
  {"event": "start", "stages": [{"id": ..., "label": ..., "weight": seconds}, ...]}
  {"event": "stage", "stage": id}
  {"event": "result", "ok": true, "bytes": n, "sha256": ..., "name": ..., "disc_id": n, "warning": carin_disc's or null,
   "contents": {"roads": n, "house_numbers": n, "places": n}}
  {"event": "result", "ok": false, "stage": failed stage, or null if it isn't known (then it's the last one said),
   "error": for the owner, "error_type": ..., "reason": carin_disc's or null, "detail": ..., "traceback": ... or null}
"""
import argparse
import contextlib
import errno
import multiprocessing
import os
import shutil
import sys
import time
import zipfile
import zlib
from concurrent import futures
from concurrent.futures.process import BrokenProcessPool

if not __package__:
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from openlion import (carin, carin_airports, carin_build, carin_check, carin_disc, carin_kept, carin_poi,  # noqa: E402
                      carin_signature, make_card, pipeline, resources)
from openlion.compat import error_name, safe_traceback  # noqa: E402
from openlion.make_card import Failed  # noqa: E402

# (stage, label, seconds for all of Australia on a fast computer with nothing read yet)
STAGES = [
    ("check", "Checking your factory disc", 2),
    ("read", "Reading roads, suburbs and places", 270),
    ("network", "Joining up the roads", 200),
    ("streets", "Fitting the streets onto the disc", 520),
    ("numbers", "Adding house numbers", 195),
    ("pois", "Adding points of interest", 50),
    ("layout", "Laying out the disc", 280),
    ("finish", "Writing and checking the new disc", 10),
]
READS = ("roads7", "boundaries4", "pois3", "addr1")
BAD_DOWNLOAD = ("PBF error", "failed to uncompress", "no G-NAF ADDRESS_DETAIL")      # osmium's words, and gov_addr's
LARGEST_NEW_MAP = 200_000_000           # bytes a new image can be longer than the factory's (measured: 63 million)
READS_ROOM = 5_000_000_000              # the reads, and on a small computer the file of where every point is

# Where the streets don't all fit before the disc's licensing block, those nearest here go first and the rest go past it.
# The disc that worked in a car was laid out this way.
MELBOURNE = (144.963, -37.814)
ALL_FITS = {21373}                      # disc numbers: V19 has room for everything. Not known of a version we haven't seen


class StageFailed(Exception):
    """The map wasn't built. Holds the fields for the result, from the process that knows them."""


class Out(make_card.Out):
    def start_stage(self, name):
        self.stage = name
        if self.as_json:
            self.emit("stage", stage=name)
        else:
            print(f"== {dict((s, label) for s, label, _ in STAGES)[name]}", flush=True)


def streets_first(disc):
    return None if disc.edition.disc_id in ALL_FITS and not disc.warning else MELBOURNE


def run(pbf, factory, work, out, addresses=None, as_json=False, memory_mode=None, states=None):
    """states: full street detail only for these, e.g. {"victoria"}; major roads stay national."""
    o = Out(as_json)
    o.emit("start", stages=[{"id": s, "label": label, "weight": w} for s, label, w in STAGES])
    try:
        o.start_stage("check")
        if not os.path.isfile(factory):
            raise Failed("The image of the factory disc isn't there any more. Choose it again.")
        if not os.path.isfile(pbf):
            raise Failed("The OpenStreetMap download isn't there any more. Download it again.")
        if addresses and not os.path.isfile(addresses):
            raise Failed("The G-NAF house number download isn't there any more. Download it again.")
        if not os.path.isdir(_folder(out)):
            raise Failed("The folder for the new disc image isn't there any more. Choose another.")
        carin_disc.clear_the_way(out, factory)
        disc = carin_disc.look(factory)
        os.makedirs(work, exist_ok=True)
        _need_room(work, out, len(disc.img))
        print(f"factory disc: {disc.edition.name}, map release {disc.edition.map_release}", flush=True)
        if disc.warning:
            print(disc.warning, flush=True)

        o.start_stage("read")
        if make_card.reset_cache(pipeline.inputs_of(pbf), work, None, addresses):
            print("reusing cached OSM reads from an earlier run", flush=True)
        sources = _read_maps(pbf, addresses, work, resources.make_plan(memory_mode))

        first = None if states else streets_first(disc)
        try:
            new = _in_own_process(_new_map, factory, sources, states, first, as_json)
        except StageFailed:
            raise
        except Exception:
            o.stage = None                  # that went with the process
            raise

        o.start_stage("finish")
        finished = _finished(disc.img, new.db)
        carin_disc.save_new(out, finished)
        o.emit("result", ok=True, bytes=len(finished), sha256=carin_disc.sha256(finished), name=disc.edition.name,
               disc_id=disc.edition.disc_id, warning=disc.warning, contents=new.contents)
        if not as_json:
            print(f"done: {len(finished) / 1e6:.0f} MB")
        return 0
    except Exception as e:  # report every failure as a result line, the app shows it
        said = _what_went_wrong(e, o.stage)
        o.emit("result", ok=False, **said)
        if not as_json:
            print(f"FAILED during {said['stage'] or 'the build'}: {said['error']}", said["traceback"] or said["detail"] or "",
                  sep="\n", file=sys.stderr)
        return 1


def _need_room(work, out, factory_bytes):
    """Say so now, not halfway, if a disk is too full. The two folders can be on one disk or on two."""
    new_disc = factory_bytes + LARGEST_NEW_MAP
    for folder, needed in ((work, READS_ROOM + new_disc), (_folder(out), new_disc)):
        free = shutil.disk_usage(folder).free
        if folder == work:
            free += sum(e.stat().st_size for e in os.scandir(work) if e.is_file())      # an earlier build's reads
        if free < needed:
            raise Failed(f"The build needs about {needed / 1e9:.1f} GB free on the disk, and there's {free / 1e9:.1f} GB. "
                         "Free some space and try again.")


def _folder(path):
    return os.path.dirname(os.path.abspath(path))


def _read_maps(pbf, addresses, work, plan):
    """The reads the disc is made from, made now or by an earlier build. -> carin_build.Sources"""
    def cache(name):
        return os.path.join(work, f"{name}_AU.pickle")

    jobs = [(name, "AU", pbf, pipeline.AU_BBOX, cache(name), plan.node_index(work, f"nodes_{name}_AU"))
            for name in READS if not pipeline.cache_ok(cache(name))]
    if addresses and not pipeline.cache_ok(cache(pipeline.GNAF)):
        jobs.append((pipeline.GNAF, "AU", addresses, pipeline.AU_BBOX, cache(pipeline.GNAF), "flex_mem"))
    if jobs:
        workers = min(plan.read_workers, len(jobs))
        pipeline.log(f"reading OSM: {len(jobs)} reads, {workers} at a time")
        with futures.ProcessPoolExecutor(max_workers=workers, max_tasks_per_child=1,
                                         mp_context=multiprocessing.get_context("spawn")) as pool:
            done = pool.map(pipeline._read_job, jobs)
            for job in jobs:
                with _readable(addresses if job[0] == pipeline.GNAF else pbf):
                    name, _code, seconds, _peak = next(done)
                pipeline.log(f"  read {name}: {seconds:.0f}s")
    numbers = (cache("addr1"), cache(pipeline.GNAF)) if addresses else (cache("addr1"),)
    airports = _in_own_process(carin_airports.read, pbf)
    return carin_build.Sources(cache("roads7"), cache("boundaries4"), cache("pois3"), airports, numbers)


@contextlib.contextmanager
def _readable(download):
    """Name a download that's damaged. Any other trouble while reading it, a full disk or a fault of ours, isn't its doing."""
    try:
        yield
    except (RuntimeError, ValueError, zipfile.BadZipFile, zlib.error) as e:
        if "Could not resize file" in str(e):       # osmium's file of where every point is
            raise OSError(errno.ENOSPC, str(e)) from e
        if isinstance(e, (RuntimeError, ValueError)) and not any(words in str(e) for words in BAD_DOWNLOAD):
            raise
        raise Failed(f"{os.path.basename(download)} can't be read. Download it again.") from e


def _in_own_process(job, *args):
    """What job(*args) returns. It runs in a process that ends with it, so all its memory is handed back: the build's
    biggest part is over before the disc's copies are made."""
    with futures.ProcessPoolExecutor(max_workers=1, mp_context=multiprocessing.get_context("spawn")) as pool:
        return pool.submit(job, *args).result()


def _new_map(factory, sources, states, first, as_json):
    """Reads the disc again, rather than be sent it: a copy in each process would be held to the end."""
    o = Out(as_json)
    o.stage = "network"
    try:
        db = carin.read_db(carin_disc.look(factory).img)[1]
        return carin_build.new_map(carin_build.Factory(db), sources, states=states, first=first, stage=o.start_stage)
    except Exception as e:
        raise StageFailed(_what_went_wrong(e, o.stage)) from None


def _finished(factory_img, new_db):
    """The new disc's image, checked as a whole."""
    factory = carin_build.Factory(carin.read_db(factory_img)[1])
    img = carin_build.finished_disc(factory_img, factory, carin_kept.Kept.of(factory), new_db)
    if not carin_signature.fits(img, carin_signature.PUBLIC_KEY):
        raise NotGood("VDO's signature doesn't fit the new disc")
    made = carin.read_db(img)[1]
    found = carin_check.problems(made, factory.db)
    if found:
        raise NotGood("the new map has faults: " + ", ".join(f"{kind} {count}" for kind, count in sorted(found.items())))
    if not carin_poi.is_ours(made):
        print("OpenLion HQ isn't on this disc: OpenLion won't know it as its own", flush=True)
    return img


class NotGood(Exception):
    """The finished disc didn't pass a check, so it wasn't saved."""


def _what_went_wrong(e, stage):
    """The fields of a failed build's result."""
    if isinstance(e, StageFailed):
        return e.args[0]
    said = {"stage": stage, "error": carin_disc.why_not(e), "error_type": error_name(e), "reason": None, "detail": None,
            "traceback": None}
    if isinstance(e, carin_disc.NotUsable):
        said.update(error=str(e), reason=e.reason, detail=e.detail)
    elif isinstance(e, NotGood):
        said.update(error="The new disc didn't pass its checks, so it wasn't saved. Please report this.", detail=str(e))
    elif isinstance(e, Failed):
        said.update(error=str(e), detail=str(e.__cause__) if e.__cause__ else None)
    else:
        said.update(detail=str(e), traceback=safe_traceback())
        if isinstance(e, BrokenProcessPool):
            said["error"] = ("The computer stopped the build, most likely because it ran out of memory. "
                             "Close other programs and try again.")
    return {name: _without_home(text) for name, text in said.items()}


def _without_home(text):
    """An error on Windows can have the folder with its backslashes doubled, or with forward ones."""
    home = os.path.expanduser("~")
    if text and home not in ("", "~"):
        for written in (home, home.replace("\\", "\\\\"), home.replace("\\", "/")):
            text = text.replace(written, "~")
    return text


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("pbf", help="OSM extract of Australia")
    ap.add_argument("factory", help="image of the owner's VDO map disc")
    ap.add_argument("work", help="working folder (cached OSM reads)")
    ap.add_argument("out", help="disc image to create")
    ap.add_argument("--addresses", help="G-NAF zip (data.gov.au): house numbers for streets OSM has none on")
    ap.add_argument("--memory", choices=("auto", "low", "high"), help="memory plan (default: decide from free RAM)")
    ap.add_argument("--states", help="full street detail only for these, e.g. VIC,TAS; major roads stay national")
    ap.add_argument("--json", action="store_true", help="one JSON object per line, for the app")
    a = ap.parse_args(argv)
    codes = [code.strip().upper() for code in a.states.split(",")] if a.states else []
    if not set(codes) <= set(carin_build.STATES):
        ap.error(f"--states takes {', '.join(carin_build.STATES)}")
    states = {carin_build.STATES[code] for code in codes} or None
    started = time.time()
    code = run(a.pbf, a.factory, a.work, a.out, a.addresses, a.json, a.memory, states)
    if not a.json:
        print(f"{time.time() - started:.0f}s")
    return code


if __name__ == "__main__":
    sys.exit(main())
