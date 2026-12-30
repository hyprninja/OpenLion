"""The one way the engine fetches anything from the internet.

HTTPS only, and only from the hosts asked for: a redirect anywhere else is refused before it
is followed. Answers have a size limit, a server that goes quiet is given up on, and an
answer that is cut short is an error, not a small answer.

Certificates are checked against the system's list and certifi's. macOS gives Python a list
that lacks some current authorities (GlobalSign Root R46, used by Main Roads WA and the ACT).
"""
import functools
import json
import os
import ssl
import urllib.parse
import urllib.request

import certifi

USER_AGENT = "OpenLion (https://github.com/hyprninja/OpenLion)"
TIMEOUT = 120               # seconds to wait for the next bytes
MAX_ANSWER = 256 << 20      # the largest answer held in memory (they are under 20 MB)
MAX_FILE = 4 << 30          # the largest file saved (Victoria's speed zones are about 500 MB)
CHUNK = 1 << 20


class DownloadError(OSError):
    """An answer OpenLion won't use."""


class _StayOnHosts(urllib.request.HTTPRedirectHandler):
    def __init__(self, hosts):
        self.hosts = hosts

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        _check(newurl, self.hosts)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _check(url, hosts):
    u = urllib.parse.urlsplit(url)
    if u.scheme != "https" or (u.hostname or "").lower() not in hosts:
        raise DownloadError(f"refusing to download from {u.scheme}://{u.hostname}: expected https from {', '.join(sorted(hosts))}")


@functools.lru_cache(maxsize=1)
def _certificates():
    context = ssl.create_default_context()
    context.load_verify_locations(certifi.where())
    return context


def _open(url, hosts, timeout, body=None):
    hosts = {h.lower() for h in hosts or [urllib.parse.urlsplit(url).hostname or ""]}
    _check(url, hosts)
    headers = {"User-Agent": USER_AGENT}
    if body is not None:
        headers["Content-Type"] = "application/json"
    opener = urllib.request.build_opener(urllib.request.HTTPSHandler(context=_certificates()), _StayOnHosts(hosts))
    return opener.open(urllib.request.Request(url, data=body, headers=headers), timeout=timeout)


def _chunks(response, limit):
    size = 0
    while block := response.read(CHUNK):
        size += len(block)
        if size > limit:
            raise DownloadError(f"the answer is over {limit >> 20} MB, far bigger than expected")
        yield block
    if response.length:         # bytes the server announced but never sent
        raise DownloadError(f"the download was cut short after {size:,} bytes")


def fetch(url, params=None, hosts=None, body=None, timeout=TIMEOUT, limit=MAX_ANSWER):
    """The answer to one request, as bytes. hosts defaults to the URL's own; body (any JSON value) is posted."""
    if params:
        url += "?" + urllib.parse.urlencode(params)
    with _open(url, hosts, timeout, None if body is None else json.dumps(body).encode()) as r:
        return b"".join(_chunks(r, limit))


def fetch_json(url, params=None, **options):
    return json.loads(fetch(url, params, **options).decode("utf-8"))


def save(url, path, hosts=None, timeout=TIMEOUT, limit=MAX_FILE):
    """Download a file. path only appears once all of it has arrived."""
    part = path + ".part"
    with _open(url, hosts, timeout) as r, open(part, "wb") as f:
        for block in _chunks(r, limit):
            f.write(block)
    os.replace(part, path)
