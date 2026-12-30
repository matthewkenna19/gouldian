# Gouldian

A personal, non-commercial bird field guide and logbook that installs on a phone as a web app.

- Field guide for the world's birds, with fuller accounts for Australia: photos, old illustrated plates, calls, sighting maps.
- **Nearby**: choose a place on the map and a month to list the birds recorded there, each with its old plate, a photo and its call; narrow the list by size and colour; download everything for the place to use with no signal.
- World guide by region, country and bird family.
- Identify from a description (Australian accounts), wish lists, birding sessions with eBird export, life list.
- Works offline once opened; pictures, calls and maps can be downloaded as packs (Settings, the cog at the top right).

## Install on an iPhone

Open the site in Safari, tap the Share button, then **Add to Home Screen**.

## Where the content comes from

| Content | Source | Licence |
| --- | --- | --- |
| Names and codes | eBird/Clements checklist | Cornell Lab terms of use |
| Traits | BIRDBASE v2025.1 (Şekercioğlu et al. 2025, Scientific Data) | as published |
| Photos | iNaturalist contributors (a few from Wikimedia Commons), credited beside each one | Creative Commons (CC0, BY, BY-NC, BY-SA, BY-NC-SA) |
| Calls | iNaturalist and xeno-canto recordists (xeno-canto recordings found through GBIF), credited beside each one | Creative Commons (CC0, BY, BY-NC, BY-SA, BY-NC-SA) |
| Plates | John Gould, Buffon, Morris, Audubon, Keulemans and other illustrators up to 1930 | public domain, via Project Gutenberg and Wikimedia Commons |
| Sighting maps, Nearby lists | GBIF occurrence records | per dataset, see gbif.org |
| Map | Leaflet; tiles and data © OpenStreetMap contributors | BSD-2; ODbL |
| Land outline | Natural Earth | public domain |
| Fonts | Figtree, Newsreader | SIL Open Font License |

Australian descriptions and field marks, and the colour notes for other birds, were written by Claude from general knowledge and
should be checked against a field guide.
Many of the photos and recordings are licensed for non-commercial use only, so this project must stay non-commercial.

## How it is put together

`index.html` is the whole app (plain HTML, CSS and JavaScript, no build step needed to run it). The other files are data:
JSON indexes; Australian pictures in sprite sheets (`ph`, `pl`, `cp`) and call packs (`c`); world plates (`wl`); world photos
(`wp`), calls (`wc`) and male, female and juvenile photos (`wx`) as one file each; list icons (`t`); and map grids (`wm`).
`sw.js` keeps the app and what you have viewed on the device for offline use.

World calls, labelled photos and the plates found on Wikimedia Commons are served from a second repository,
[gouldian-media](https://github.com/matthewkenna19/gouldian-media), because a GitHub Pages site may not exceed 1 GB.

`tools/plates` and `.github/workflows/plates.yml` are the search for old plates: a GitHub Actions job looks in each species'
illustrations category on Wikimedia Commons, keeps public-domain coloured drawings dated 1930 or earlier, and saves them to the
branch `plates-data`. It is started by changing `tools/plates/run.json`.
