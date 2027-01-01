"""Check the site before it goes out. Run from the top of this branch: python3 tools/check_site.py

- every file the page or its stylesheet names is there
- every in-page link lands on something
- nothing is loaded from another company's server
- both installers are linked, and both links are to the same release
"""
import html.parser, pathlib, re, sys

SITE = pathlib.Path(__file__).resolve().parent.parent / "docs"
LOADED = {("link", "href"), ("script", "src"), ("img", "src"), ("audio", "src"), ("iframe", "src")}


class Page(html.parser.HTMLParser):
    def __init__(self):
        super().__init__()
        self.ids, self.anchors, self.loaded, self.downloads = [], [], [], {}

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if "id" in attrs:
            self.ids.append(attrs["id"])
        if tag == "a" and attrs.get("href", "").startswith("#"):
            self.anchors.append(attrs["href"][1:])
        if "data-download" in attrs:
            self.downloads.setdefault(attrs["data-download"], set()).add(attrs["href"])
        if attrs.get("rel") != "canonical":     # names the page's own address, loads nothing
            self.loaded += [attrs[a] for t, a in LOADED if t == tag and a in attrs]


def problems(site):
    page = Page()
    page.feed((site / "index.html").read_text(encoding="utf-8"))
    css = (site / "assets" / "site.css").read_text(encoding="utf-8")
    script = (site / "assets" / "site.js").read_text(encoding="utf-8")
    files = page.loaded + ["assets/" + u for u in re.findall(r"url\(([^)]+)\)", css)]
    files += [f"assets/{v}.mp3" for v in re.findall(r'data-voice="(\w+)"', (site / "index.html").read_text(encoding="utf-8"))]
    for f in files:
        if "//" in f:
            yield f"loaded from another server: {f}"
        elif not (site / f).is_file():
            yield f"missing file: {f}"
    yield from (f"link to nowhere: #{a}" for a in page.anchors if a not in page.ids)
    yield from (f"id used twice: {i}" for i in set(page.ids) if page.ids.count(i) > 1)
    yield from (f"script needs a missing id: {i}" for i in set(re.findall(r"getElementById\('(\w+)'\)", script)) if i not in page.ids)
    if set(page.downloads) != {"windows", "mac"} or any(len(u) != 1 for u in page.downloads.values()):
        yield f"download links differ or are missing: {page.downloads}"
    elif len({re.search(r"/download/([^/]+)/", next(iter(u)))[1] for u in page.downloads.values()}) != 1:
        yield "the Windows and Mac links are for different releases"


if __name__ == "__main__":
    found = list(problems(SITE))
    print("\n".join(found) or "site is fine")
    sys.exit(bool(found))
