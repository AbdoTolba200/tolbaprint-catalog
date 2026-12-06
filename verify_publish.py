#!/usr/bin/env python3
"""Publish gate for the tolbaprint-catalog repository.

Run it in front of whatever publishes: it refuses (exit 1) unless the catalog is internally consistent and has not
lost a large part of itself. Nothing is written when it fails, so a bad generation cannot reach main.

What it checks, in order:
  1. MANIFEST.sha256 parses, and its line for the zip matches the zip's own sha256.
  2. Every zip entry sits under catalog/, every entry hash matches the manifest, and no manifest entry is missing.
  3. index.json parses, identity ids are unique, and the identity count is inside a sane band: above an absolute
     floor, and no lower than --max-shrink percent of the last published count when one is recorded.
  4. Every shard parses, and every profile id in a shard resolves to an identity id that exists in index.json.

On success it rewrites VERSION.json (identity count, make count, zip sha256, build time) unless --no-version is given.
VERSION.json is a root file the app never fetches; it exists so a person can see which catalog a build was.
"""
import argparse
import hashlib
import json
import re
import sys
import zipfile
from datetime import datetime, timezone
from pathlib import Path

ZIP = "tolbaprint-catalog.zip"
MANIFEST = "MANIFEST.sha256"
PREFIX = "catalog/"
IDENTITY_FLOOR = 1000


MAKE_ALIASES = {
    "hewlett-packard": "hp", "hewlett packard": "hp", "lexmark international": "lexmark",
    "seiko epson": "epson", "kyocera mita": "kyocera", "kyocera-mita": "kyocera",
    "oki data": "oki", "okidata": "oki", "fujixerox": "fuji xerox",
}
NOISE = re.compile(r"\b(series|printer)\b")
NON_ALNUM = re.compile(r"[^a-z0-9]+")


def fail(problems, line):
    problems.append(line)


def alnum(s):
    return NON_ALNUM.sub("", s.lower())


def make_key(raw):
    m = raw.strip().lower()
    return alnum(MAKE_ALIASES.get(m, m))


def model_key(raw_model, raw_make):
    """Mirror of CatalogKey.model: the same normalisation the app matches on, so a duplicate here is a real collision."""
    m = NOISE.sub("", raw_model.strip().lower()).strip()
    mk = raw_make.strip().lower()
    if mk:
        canon = MAKE_ALIASES.get(mk, mk)
        spellings = [mk] + [k for k, v in MAKE_ALIASES.items() if v == canon]
        for sp in dict.fromkeys(spellings):
            stripped = re.sub("^" + re.escape(sp) + r"\s+", "", m)
            if stripped != m:
                m = stripped
                break
    return alnum(m)


def identity_key(raw_make, raw_model):
    return make_key(raw_make) + "|" + model_key(raw_model, raw_make)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("dir", nargs="?", default=".", help="repository folder holding the zip and MANIFEST.sha256")
    ap.add_argument("--max-shrink", type=float, default=5.0, help="percent the identity count may fall below the last published count")
    ap.add_argument("--floor", type=int, default=IDENTITY_FLOOR, help="absolute minimum identity count")
    ap.add_argument("--no-version", action="store_true", help="do not write VERSION.json")
    a = ap.parse_args()

    root = Path(a.dir)
    problems = []
    zip_path = root / ZIP
    man_path = root / MANIFEST
    if not zip_path.is_file():
        print(f"FAIL: no {ZIP} in {root}")
        return 1
    if not man_path.is_file():
        print(f"FAIL: no {MANIFEST} in {root}")
        return 1

    zip_bytes = zip_path.read_bytes()
    zip_sha = hashlib.sha256(zip_bytes).hexdigest()

    manifest = {}
    for line in man_path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        parts = line.split(None, 1)
        if len(parts) != 2 or len(parts[0]) != 64:
            fail(problems, f"manifest line is malformed: {line[:40]!r}")
            continue
        digest, name = parts[0].lower(), parts[1].strip().lstrip("*")
        if name in manifest:
            fail(problems, f"manifest lists {name} twice")
        manifest[name] = digest

    if manifest.get(ZIP) != zip_sha:
        fail(problems, f"zip sha256 {zip_sha} does not match the manifest line {manifest.get(ZIP)}")

    identities = []
    profiles = {}
    try:
        with zipfile.ZipFile(zip_path) as z:
            names = [n for n in z.namelist() if not n.endswith("/")]
            seen = set()
            for n in names:
                if not n.startswith(PREFIX):
                    fail(problems, f"zip entry outside {PREFIX}: {n}")
                    continue
                rel = n[len(PREFIX):]
                # The published zip carries its own copy of the manifest, which cannot list itself. The app skips it
                # in CatalogArchive.stage for the same reason, so the gate does too.
                if rel == MANIFEST:
                    continue
                if rel not in manifest:
                    fail(problems, f"zip entry not in the manifest: {rel}")
                    continue
                data = z.read(n)
                if hashlib.sha256(data).hexdigest() != manifest[rel]:
                    fail(problems, f"hash mismatch for {rel}")
                seen.add(rel)
                if rel == "index.json":
                    index = json.loads(data)
                elif rel.startswith("shards/") and rel.endswith(".json"):
                    profiles[rel] = json.loads(data)
            for rel in manifest:
                if rel != ZIP and rel not in seen:
                    fail(problems, f"manifest entry missing from the zip: {rel}")
    except zipfile.BadZipFile as e:
        print(f"FAIL: the zip does not open: {e}")
        return 1

    try:
        makes = index.get("makes", [])
        rows = [line.split("\t") for line in index.get("entries", "").splitlines() if line.strip()]
    except Exception as e:
        print(f"FAIL: index.json does not parse: {e}")
        return 1

    if not makes:
        fail(problems, "index.json lists no makes")
        makes = []
    keys = []
    for row in rows:
        if len(row) != 3:
            fail(problems, f"index entry is not make-index, model, mdl: {row}")
            continue
        try:
            make = makes[int(row[0])]
        except (ValueError, IndexError):
            fail(problems, f"index entry points at no make: {row}")
            continue
        keys.append(identity_key(make, row[1]))

    # Two identities that normalise to the same key are the failure the app cannot see: an exact lookup returns
    # neither of them, so both printers go unnamed. Caught here instead.
    dupes = len(keys) - len(set(keys))
    if dupes:
        fail(problems, f"{dupes} identities collide on the key the app matches with")
    count = len(rows)
    if count < a.floor:
        fail(problems, f"identity count {count} is below the floor of {a.floor}")

    known = set(keys)
    unresolved = 0
    total_profiles = 0
    for rel, shard in sorted(profiles.items()):
        make = shard.get("make", "")
        ps = shard.get("profiles", {})
        if not ps:
            fail(problems, f"{rel} carries no profiles")
        for pid, p in ps.items():
            total_profiles += 1
            ident = p.get("identity", {})
            k = identity_key(ident.get("make") or make, ident.get("model") or "")
            if k not in known:
                unresolved += 1
    if unresolved:
        fail(problems, f"{unresolved} profiles in shards do not resolve to an identity in index.json")

    previous = None
    version_path = root / "VERSION.json"
    if version_path.is_file():
        try:
            previous = json.loads(version_path.read_text(encoding="utf-8")).get("identities")
        except Exception:
            previous = None
    if previous:
        allowed = int(previous * (1 - a.max_shrink / 100.0))
        if count < allowed:
            fail(problems, f"identity count fell from {previous} to {count}, more than {a.max_shrink}%")

    if problems:
        for p in problems:
            print(f"FAIL: {p}")
        print(f"nothing published: {len(problems)} problem(s)")
        return 1

    print(f"OK: {count} identities, {len(makes)} makes, {total_profiles} profiles in {len(profiles)} shards")
    print(f"OK: zip sha256 {zip_sha}")
    if not a.no_version:
        version_path.write_text(json.dumps({
            "identities": count,
            "makes": len(makes),
            "profiles": total_profiles,
            "shards": len(profiles),
            "zip_sha256": zip_sha,
            "built_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        }, indent=2) + "\n", encoding="utf-8")
        print(f"OK: wrote {version_path.name}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
