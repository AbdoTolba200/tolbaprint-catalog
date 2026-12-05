# TolbaPrint printer catalog

Derived facts about printer models, used by the TolbaPrint app to recognise a printer model and to hold per-model data (images, tray positions, error codes) as that data is added.

## What is here
Three files at the repository root:
- `tolbaprint-catalog.zip`: the catalog. Inside: `catalog/index.json` (6,002 model identities, 65 makes, no capabilities), `catalog/shards/<make>.json` (one file per make with every model profile for that make), the generator `build_catalog.py`, and a README.
- `MANIFEST.sha256`: sha256 of the zip (last line) and of every file inside it. Verify the zip first, then each unzipped file.
- `README.md`: this file.

The app downloads the zip once, verifies it, unpacks it into private storage and reads from disk after that.

An identity is not a hardware count. Ricoh, NRG, Lanier, Savin, Gestetner and Infotec are largely the same engines under different names.

## Source and licence
Built from the OpenPrinting foomatic-db (https://github.com/OpenPrinting/foomatic-db). The profiles contain facts only (names, technology, colour, duplex, paper sizes, tray names, media types, resolutions, speed, driver names). No PPD files or driver code are copied. foomatic-db is GPL-2.0 and its PPD files carry their own licences (mostly MIT); each profile records its source record in `source`. Capability fields are hints. The app takes capabilities from the live printer.
The `images`, `hotspots`, `error_codes` and `quirks` fields are empty. They are filled per model as data is observed or a vendor source is found, and each item must record its own source and licence.

## Regenerate
```
git clone --depth 1 https://github.com/OpenPrinting/foomatic-db.git
cd foomatic-db/db/source
python3 /path/to/build_catalog.py     # writes /tmp/out/catalog (index.json, shards/)
```
Output is deterministic for a given foomatic-db commit. Python 3, standard library only.
