<p align="center">
  <img src="app/src/OpenLion/Assets/logo.png" alt="OpenLion logo" width="160">
</p>

<h1 align="center">OpenLion 3</h1>

<p align="center"><b>New maps for your Holden's factory sat nav.<br>Now for the VY and VZ Commodore too.</b></p>

<p align="center">
  <a href="https://github.com/hyprninja/OpenLion/releases/latest"><b>Download for Windows or Mac</b></a>
  · <a href="https://openlion.io">openlion.io</a>
  · <a href="#will-it-work-in-my-car">Will it work in my car?</a>
  · <a href="#how-it-works">How it works</a>
  · <a href="#questions">Questions</a>
</p>

The sat nav in your Commodore still works. Its maps are what's out of date: Holden's last update for the VE came out in 2016, and the newest VY/VZ disc we've seen is from 2012. Every suburb and road built since is missing.

OpenLion is a free app that fixes that. It takes the map card or disc that came with your car, builds new maps from today's [OpenStreetMap](https://www.openstreetmap.org), and makes you a new card or disc to put in its place. Nothing in the dash is changed.

### iQ Maps: VE Commodore Series II

| Before: factory card | After: OpenLion card |
|---|---|
| ![The factory map shows an empty block next to Worland Road, with no streets](docs/images/before.jpg) | ![The OpenLion map shows Cruse Street and the new subdivision's streets along Worland Road](docs/images/after.jpg) |

Same spot, same car. The factory map stops at Worland Road. The OpenLion card has Cruse Street and every street in the new estate.

### VDO Maps: VY and VZ Commodore

| Before: factory disc | After: OpenLion disc |
|---|---|
| ![The factory map shows mostly empty land south of Sayers Road, with a handful of streets](docs/images/vz-before.jpg) | ![The OpenLion map shows full estates of streets south of Sayers Road, with Morris Road, Leakes Road and Derrimut Road named](docs/images/vz-after.jpg) |

Same area, same car, same 500 m scale. The factory disc has open land south of Sayers Road. The OpenLion disc has the streets that have been built there since.

## What's new in version 3

- **VDO Maps.** OpenLion now builds new map discs for the VY and VZ Commodore, for all of Australia.
- **One app for both.** Put in your card or your disc, and OpenLion works out which it is and shows you the right steps.
- **Better iQ Maps.** Main roads join up properly for planning long trips, and junctions, ramps and exit signs follow the factory maps much more closely.
- **Better address search in iQ Maps.** Find a road by its route number (M1) or its second name, and a street on a suburb border under both suburbs.

Already have an OpenLion card with iQ Maps? Build a new one with version 3 to get the better maps.

## Will it work in my car?

| Your car | Its navigation | Maps come on | Supported? |
|---|---|---|---|
| **VE Commodore Series II** (MY11–MY16) | Holden iQ | SD card in the dash | **Yes: iQ Maps** |
| **VY and VZ Commodore** | Siemens VDO (VDO Dayton) | CD | **Yes: VDO Maps** |
| **VE Commodore Series I** | Blaupunkt | A different format again | Not yet. [You can help](https://github.com/hyprninja/OpenLion/issues/new?template=add_car.yml) |
| **Anything else** | | | [Ask us](https://github.com/hyprninja/OpenLion/issues/new?template=car_question.yml) |

These are the factory cards and discs OpenLion knows:

| | Year and code |
|---|---|
| **iQ Maps** (card) | MY10 (CD_7172) · MY12 (CD_7597) · MY13 (CD_7924) · MY15 (CD_8217) · MY17 (CD_8418) |
| **VDO Maps** (disc) | 2004 (11175) · 2005, V12 (15210) · 2007, V14 (19408) · 2012, V19 (21373) |

You don't need to look these up. OpenLion checks your card or disc and tells you which one it is.

**Got one that isn't listed?** With iQ Maps, OpenLion stops before anything is built. With VDO Maps, it can often still use the disc, and warns you first. Either way, please [tell us about it](https://github.com/hyprninja/OpenLion/issues/new/choose) so it can be added.

## What you get

| | iQ Maps | VDO Maps |
|---|---|---|
| Maps of | Australia, New Zealand or both | Australia (New Zealand is planned) |
| Every road in OpenStreetMap | Yes | Yes |
| One-way streets, banned turns, tolls and car ferries | Yes | Yes |
| Turn-by-turn guidance | Yes | Yes |
| Address search with house numbers | Yes | Yes |
| Points of interest | Yes | Yes |
| Speed limits | Yes | No |
| Speed camera, school zone and level crossing warnings | If you want them | No |
| A new voice | If you want one | No |

**House numbers** come from OpenStreetMap. In Australia you can add G-NAF, the government's national address file, which fills in most of the streets OpenStreetMap doesn't cover. New Zealand's come from LINZ as well, the government's official list.

**New Zealand in VDO Maps.** The 2012 disc already has New Zealand on it. Your new disc keeps that part exactly as it was.

**Fresh maps whenever you like.** OpenStreetMap changes every day. Run OpenLion again any time for a new card or disc.

### Extras for iQ Maps

- **More speed limits.** Add official government limits on roads OpenStreetMap has none for. Where it has one, that's kept.

  <details>
  <summary>Where the extra speed limits come from</summary>

  | Where | Source | Roads gained |
  |---|---|---|
  | Victoria | Speed zones, Department of Transport and Planning | about 132,000 km |
  | New South Wales | Speed zones, Transport for NSW | about 107,000 km |
  | Western Australia | Signposted limits, Main Roads WA | about 8,000 km |
  | ACT | Road network speed zones, ACT Government | about 2,300 km |
  | Tasmania | State roads only, Department of State Growth | about 1,200 km |
  | New Zealand | National Speed Limit Register, NZTA | about 55,000 km |

  Queensland, South Australia and the Northern Territory don't publish up-to-date speed limits in an open format, so they're not offered.
  </details>
- **Speed camera warnings** for fixed, red-light and point-to-point cameras. They come from the official lists in Victoria and the ACT, and from OpenStreetMap everywhere else.
- **School zone and level crossing warnings**, like the factory maps. They come from OpenStreetMap, plus official lists in NSW and WA.
- **A new voice.** Listen to each in the app before you choose. Both need the unit's language set to English (UK).
  - **Elodie** is a warm, relaxed Australian woman's voice, named as a nod to DankPods' EFM Toledo. She says common instructions in longer phrases, so she sounds much smoother than the factory voice.
  - **Jimbo** is an 11/10 bogan who still gets you there but has opinions about it (contains swearing).

## What you need

**For either one:**

- A **Windows 10 or 11 PC (64-bit)**, or a **Mac with Apple silicon (M1 or later) and macOS 12 or later**.
- **8 GB of memory or more**, and **about 10 GB of free disk space**.
- An **internet connection**. The maps are about 1 GB to download, and G-NAF house numbers about 1.9 GB more.

| For iQ Maps | For VDO Maps |
|---|---|
| Your **factory SD card** ([how to take it out](https://www.autoinstruct.com.au/manufacturer/holden/ve-commodore/holden-iq-navigation-upgrade/)) | Your **factory map disc** and a disc drive, or an image of the disc |
| A **blank SD card**, 2 to 32 GB. Full-size, or a microSD in an adapter | A **blank CD** and a CD burner. It can be on another computer |

## How it works

1. **Install OpenLion.** [Download it here](https://github.com/hyprninja/OpenLion/releases/latest).
   - **Windows:** open `OpenLion-3.0.0.msi`. Windows may say the publisher is unknown, because the app isn't code-signed yet. Click **More info**, then **Run anyway**.
   - **Mac:** open `OpenLion-3.0.0-mac.dmg` and drag OpenLion to Applications. The first time you open it, macOS says it can't check it. Go to **System Settings › Privacy & Security**, scroll down and click **Open Anyway**.
2. **Put in your factory card or disc**, or choose an image of your disc. OpenLion copies it and checks the copy, then you can put it away somewhere safe.
3. **Choose your maps.** OpenLion downloads the latest OpenStreetMap data, then shows you the extras you can add.
4. **Build.** This takes about half an hour on a fast computer, and up to 2 hours on an older one. You can leave it running.
5. **Make your new card or disc.**
   - **iQ Maps:** put in the blank SD card. OpenLion writes the maps and reads every file back to check it.
   - **VDO Maps:** save the new disc as an image and burn it to a CD. On a Mac with a CD burner, OpenLion can burn it for you and check the result.
6. **Put it in the car.**
   - **iQ Maps:** with the car off, swap the cards. Start the car and wait for the map.
   - **VDO Maps:** cut the navigation unit's power for about a minute, then put in the new disc. Otherwise the unit can mix up the old maps in its memory with the new ones.

Want the original maps back? Put your factory card or disc back in. For VDO Maps, cut the power for a minute again first.

**Keep your factory card or disc.** Your next update is built from it.

## Your factory card is protected (iQ Maps)

OpenLion only ever reads your factory card. Before it writes to any card, it checks that it isn't your factory card, that it has no navigation maps on it, and that it's a blank SD card of a sensible size. It checks again right before writing, in case the cards were swapped. The [full list of checks](docs/iq-technical-specs.md#protecting-the-factory-card) is in the technical specifications.

**On a Mac:**

- **Lock the factory card before you put it in.** macOS adds hidden folders to any unlocked card. They don't touch the maps, but a locked card stays exactly as it was.
- **To format the blank card**, open Disk Utility, choose the card, click **Erase**, and pick **MS-DOS (FAT)** with **Master Boot Record**. If a small card ends up in the wrong format, OpenLion shows you how to fix it.
- When the card is written, press **Eject Card** before you take it out.

## Questions

**Is it really free?** Yes, and the code is open for anyone to read and use. If you'd like to help out, there are stickers and other OpenLion gear at [hyprninja.redbubble.com](https://hyprninja.redbubble.com).

**Does it change my car's software?** No. Only the maps change, plus the voice if you choose a new one. Everything else on the new card or disc is copied from your own. The one exception is optional, and only for MY13 cards: see the next question.

**What is the map program repair offered for MY13 cards?** MY13 cards have a bug in the factory's own map program: it can use up a little of the unit's memory when it looks up a road, and never give it back. OpenLion can repair that on the new card. It hasn't been shown to cause lock-ups or any other fault, and it's off unless you turn it on. It is **experimental and unsupported**: it has been checked on a computer, not in a car, and it may make no difference or stop the navigation working. You use it at your own risk, and neither OpenLion's author nor Claude, the AI that wrote the repair, accepts any liability. Your factory card isn't changed, so you can always go back to it.

**VDO Maps: the unit says an activation period has expired. What do I do?** Press OK. We've seen this when the unit starts with a new disc in. It goes away and everything works. We don't know yet why it shows.

**VDO Maps: why are only some streets listed under "Melbourne"?** On the new disc, streets are listed under their own suburb. Choose the suburb instead of the city.

**Does live traffic still work?** Not on the new maps. The factory's traffic locations point at the old map's roads. It's a small loss: SUNA, which broadcasts the traffic, is [shutting the service down](https://www.intelematics.com/connected-vehicle/roadside-safety/suna/closure.html) in Australia and New Zealand on 30 June 2027.

**Is it legal?** OpenLion includes no data from Holden, GM, Navteq, Continental, Siemens VDO or Sensis. It works only from the card or disc you already own. The new maps are built from OpenStreetMap, which is free to use under the [Open Database License](https://opendatacommons.org/licenses/odbl/), and from government open data under the licences listed in [Credits](#credits).

**Something went wrong. What now?** OpenLion saves a report with no map data in it, and shows you how to [open an issue](https://github.com/hyprninja/OpenLion/issues/new/choose). Include your car's model and year, and what happened.

**Can I improve the maps?** Yes. Anyone can edit OpenStreetMap at [openstreetmap.org](https://www.openstreetmap.org). Fix your street, and the next card or disc you build will have it.

## Technical specifications

For developers, and anyone curious about how it all works:

| Document | What's in it |
|---|---|
| **[iQ Maps](docs/iq-technical-specs.md)** | The VE's SD card: map format, supported cards, how a card is built, the engine and its commands |
| **[VDO Maps](docs/vdo-carin-technical-specs.md)** (Siemens VDO, VDO Dayton and CARiN) | The VY/VZ's map CD: format, signature, the four discs, how a disc is built. Useful for other cars with a Philips or VDO CARiN unit too |
| **[Development](docs/development.md)** | The Windows and Mac apps, repository layout, building, testing, and the data policy |

## Thanks

Thanks to **Jonny Bee**, who shared a copy of a MY17 card. That card is how OpenLion learned the newer map format, so MY17 cars can use it too.

Thanks to **Laurie N**, who shared a copy of a MY15 card, so MY15 cars can use OpenLion as well.

Thanks to **cxvabc**, who sent in the report and a copy of a MY10 (CD_7172) card, so MY10 cars can use OpenLion too.

Thanks to **agatty88-sys**, who shared a copy of a MY13 (CD_7924) card, so MY13 cars can use OpenLion too.

**For VDO Maps:** huge thanks to **bsm**, who burned and tested 25 discs in his own car, lock-ups and all, until they worked. And to **Daniel B**, who supplied the other map discs and the firmware that helped us work out why the earlier ones failed. This wouldn't exist without either of them.

Thanks also to **[OpenCarin](https://github.com/fdemusso/OpenCarin)** by Flavio De Musso and its contributors. We leaned heavily on their work: their documentation explained much of the CARiN map format, and their firmware emulator let us test discs on a computer before anyone had to burn one. **[carin6000-emu](https://github.com/lycanananas/carin6000-emu)** and **[CARiN_P38](https://github.com/daglitch/CARiN_P38)**, which build discs for other cars, taught us more of the format's rules.

## Credits

Map data © [OpenStreetMap contributors](https://www.openstreetmap.org/copyright), available under the [ODbL](https://opendatacommons.org/licenses/odbl/). The Australia and New Zealand extracts are provided by [Geofabrik](https://download.geofabrik.de).

Optional and official data, used where you choose it or where it's published:

| Data | © | Licence |
|---|---|---|
| Victorian speed zones | State of Victoria (Department of Transport and Planning) | [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) |
| NSW speed zones, school zones and level crossings | Transport for NSW | [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) |
| Western Australian speed limits and rail crossings | Main Roads Western Australia | [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) |
| ACT speed zones | ACT Government (Transport Canberra and City Services) | [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) |
| Tasmanian speed limits | State of Tasmania (Department of State Growth) | [CC BY 3.0 AU](https://creativecommons.org/licenses/by/3.0/au/) |
| New Zealand speed limits | NZ Transport Agency Waka Kotahi (National Speed Limit Register) | [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) |
| Speed camera locations | State of Victoria (Cameras Save Lives); Australian Capital Territory (Access Canberra); elsewhere OpenStreetMap contributors | [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) / ODbL |
| New Zealand addresses and suburbs | Sourced from the LINZ Data Service | [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) |
| Australian house numbers (G-NAF) | Incorporates or developed using G-NAF © Geoscape Australia, licensed by the Commonwealth of Australia | [G-NAF EULA](https://data.gov.au/data/dataset/19432f89-dc3a-4ef3-b943-5326ef1dbecc) |
| Elodie and Jimbo voices | OpenLion, made with ElevenLabs | [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) |

OpenLion is released under the [MIT License](LICENSE).

> **Disclaimer.** OpenLion is an unofficial tool, not made by, affiliated with or endorsed by Holden, General Motors, Continental or Siemens VDO. It is provided as is, with no warranty. You use it at your own risk: the author is not responsible for damaged or erased cards or discs, a navigation unit that stops working, wrong directions, or anything else. Always follow road signs and the road rules over the navigation.
