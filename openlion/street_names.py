"""How street, ferry and council names are written: which route numbers count, and when two
spellings are one street (report 46). Names here are as osm_names.normalise() leaves them,
except the raw OSM values given to route_numbers() and ferry_names()."""
import re

# ---- route numbers -----------------------------------------------------------

_SEPARATORS = re.compile(r"[;,:]")
_STATE_HIGHWAY = re.compile(r"(?:SH|STATE HIGHWAY) ?(\d{1,3}[A-Z]?)", re.ASCII)       # New Zealand
_SIGNPOSTED = re.compile(r"(SH |[ABCDMR]?)\d{1,3}[A-Z]?", re.ASCII)       # M1, B100, 40, 6A; not UR15, MR 507, SR1029
_NOT_NUMBERS = {"2WD", "4WD"}


def route_numbers(ref):
    """The road-sign numbers in an OSM ref, "M1;ACW" -> ["M1"], New Zealand's as the factory writes them ("SH 1").
    Council road codes and trail codes, which no road sign shows, are left out."""
    found = []
    for part in _SEPARATORS.split((ref or "").upper()):
        part = part.strip()
        highway = _STATE_HIGHWAY.fullmatch(part)
        number = f"SH {highway.group(1)}" if highway else part
        if _SIGNPOSTED.fullmatch(number) and number not in _NOT_NUMBERS and number not in found:
            found.append(number)
    return found


_ROAD_CODE = re.compile(r"(?:[A-Z&]{0,3}|(?:MAIN|REGIONAL|SHIRE) ROAD) ?\d+[A-Z]?")       # UR15, MR 507, MAIN ROAD 164


def is_road_code(name):
    """A council's number for a road, which no sign shows."""
    return bool(_ROAD_CODE.fullmatch(name)) and not route_numbers(name)


def sign_kind(name):
    """The kind of sign a route number is on, or None for other names: its letters, "1" for
    Highway 1 (which the factory cards mark apart) or "#" for other bare numbers."""
    match = _SIGNPOSTED.fullmatch(name)
    if not match:
        return None
    return match.group(1).strip() or ("1" if name == "1" else "#")


# What OSM calls ramps, exits and U-turn bays: ON RAMP, ONRAMP, ON-RAMP, "KINGS RAMP OF", U TURN BAY, SLIP LANE. Not BOAT RAMP ROAD
_RAMP_WORDS = re.compile(r"\b(?:O[NF]+RAMP|(?:RAMP|EXIT|ENTRY)\b(?! (?:ROAD|STREET|DRIVE|AVENUE|LANE|WAY|TRACK|COURT|PLACE)\b)"
                         r"|U[ -]?TURN|TURNOFF|TURNING LANE|SLIP (?:ROAD|LANE))\b", re.IGNORECASE)


def is_ramp_name(name):
    return bool(name and _RAMP_WORDS.search(name))


# ---- spellings of one street -------------------------------------------------

STREET_TYPES = {
    "AV": "AVENUE", "AVE": "AVENUE", "BLVD": "BOULEVARD", "BVD": "BOULEVARD", "CCT": "CIRCUIT", "CIR": "CIRCUIT",
    "CL": "CLOSE", "CR": "CRESCENT", "CRES": "CRESCENT", "CRT": "COURT", "CT": "COURT", "DR": "DRIVE",
    "ESP": "ESPLANADE", "FWY": "FREEWAY", "GR": "GROVE", "HWY": "HIGHWAY", "LN": "LANE", "PDE": "PARADE",
    "PKWY": "PARKWAY", "PL": "PLACE", "RD": "ROAD", "SQ": "SQUARE", "ST": "STREET", "TCE": "TERRACE"}
COMPASS = {"N": "NORTH", "S": "SOUTH", "E": "EAST", "W": "WEST"}


def _words_in_full(name):
    words = re.sub(r"[^A-Z0-9]+", " ", name.replace("'", "").replace("&", " AND ")).split()
    side = []
    if len(words) > 2 and (words[-1] in COMPASS or words[-1] in COMPASS.values()):       # HIGH ST N, but not AVENUE N
        side = [COMPASS.get(words[-1], words[-1])]
        words = words[:-1]
    full = [{"MT": "MOUNT", "ST": "SAINT"}.get(w, w) for w in words[:-1]]
    return full + [STREET_TYPES.get(w, w) if full else w for w in words[-1:]] + side


def spelling_key(name):
    """The same for every spelling of a street: without punctuation and spaces, and with MT, ST, RD and N
    written out. Only a match near an address tells whether two such names are one street."""
    return re.sub(r"(?<=\d) (?=\d)", "/", " ".join(_words_in_full(name))).replace(" ", "")


def same_street(a, b):
    """Two names OSM gives one road: do they differ only in spelling or word order?"""
    return spelling_key(a) == spelling_key(b) or sorted(_words_in_full(a)) == sorted(_words_in_full(b))


# ---- ferries -----------------------------------------------------------------

_FERRY_WORDS = {"ferry", "barge", "punt"}
_VEHICLE = re.compile(r"\b(?:vehicle|vehicular|car) (?=ferry)", re.IGNORECASE)


def _as_ferry(name):
    name = _VEHICLE.sub("", " ".join(name.replace(" - ", "-").split()))
    return name if _FERRY_WORDS & set(re.findall(r"[a-z]+", name.lower())) else name + " Ferry"


def ferry_names(name):
    """An OSM ferry's name and second name, worded as on the factory cards: "Wellington - Picton (Interislander)"
    -> ("Wellington-Picton Ferry", "Interislander Ferry")."""
    if not name:
        return None, None
    name = name.replace("\u2013", "-")
    route = _as_ferry(re.sub(r"\([^)]*\)", " ", name))
    brackets = re.search(r"\(([^)]*)\)", name)
    second = _as_ferry(brackets.group(1)) if brackets else None
    return route, second if second and second.lower() != "ferry" else None


# ---- councils ----------------------------------------------------------------

_COUNCIL_BEFORE = re.compile(r"^(THE )?((COUNCIL|CORPORATION) OF THE )?"
                             r"(RURAL CITY|CITY|SHIRE|TOWN|BOROUGH|MUNICIPALITY|(DISTRICT|REGIONAL|MUNICIPAL) COUNCIL) OF (?=.)")
_COUNCIL_AFTER = re.compile(r"(?<=.)( (RURAL CITY|CITY|ABORIGINAL SHIRE|SHIRE|REGIONAL|DISTRICT|MUNICIPAL|REGION|TOWN))?( COUNCIL)?$")


def council_place(name):
    """"CITY OF BALLARAT" -> "BALLARAT", "UPPER HUNTER SHIRE COUNCIL" -> "UPPER HUNTER"."""
    return _COUNCIL_AFTER.sub("", _COUNCIL_BEFORE.sub("", name), count=1)
