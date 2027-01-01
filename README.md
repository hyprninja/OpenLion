# The OpenLion website

This branch holds the website for [OpenLion](https://github.com/hyprninja/OpenLion), and nothing else. It shares no history with `main`, so the site can change without touching the app.

GitHub Pages publishes the `docs` folder (GitHub only offers the top folder or one called `docs`). **Pushing to this branch updates the live site**, usually within a minute or two.

## Look at it on your computer

```sh
python3 -m http.server 8000 --directory docs
```

Then open <http://localhost:8000>.

## Check it

```sh
python3 tools/check_site.py
```

GitHub runs the same check on every push.

## What's here

| File | What it is |
|---|---|
| `docs/index.html` | The page |
| `docs/assets/site.css`, `site.js` | Its look, and the map, voice samples, compare slider and download links |
| `docs/assets/maps.js` | Real streets for the seven suburbs, made by the tools below |
| `tools/extract_suburbs.py`, `make_maps.py` | Make `maps.js` from OpenStreetMap extracts |
| `tools/check_site.py` | The check |

`docs/CNAME` holds the web address, [openlion.io](https://openlion.io). Its DNS is at Cloudflare: `openlion.io` and `www` both point to `hyprninja.github.io`.

There is no build step. Edit the files and push.

**Download links** are written into the page for one release. When the page opens, it asks GitHub for the newest release and uses that instead, once it has both the Windows and the Mac installer. A new release needs no change here.

**Red streets** are ones whose points were nearly all drawn in OpenStreetMap after 2016, leaving out any road that also has an older stretch of the same name. That says when a street was mapped. It doesn't prove the street is missing from a factory card, so the page doesn't say so.

## Making the maps again

Needs Python with `osmium`, and the [Geofabrik](https://download.geofabrik.de) extracts for Australia and New Zealand. The numbers are each map's centre.

```sh
python3 tools/extract_suburbs.py australia-latest.osm.pbf au.json Marsden_Park:150.835:-33.700 Ripley:152.795:-27.690 Alkimos:115.690:-31.615 Mount_Barker:138.865:-35.085 Denman_Prospect:149.035:-35.305 Tarneit:144.650:-37.828
python3 tools/extract_suburbs.py new-zealand-latest.osm.pbf nz.json Rolleston:172.380:-43.600
python3 tools/make_maps.py docs/assets/maps.js au.json nz.json
```

Then change the month in the map's credit line in `docs/index.html`.

## Credits

Map data © [OpenStreetMap contributors](https://www.openstreetmap.org/copyright), ODbL. The font is [Archivo](https://github.com/Omnibus-Type/Archivo), SIL Open Font License. Everything else is under the [MIT License](LICENSE).
