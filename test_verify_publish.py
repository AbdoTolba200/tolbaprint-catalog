#!/usr/bin/env python3
"""Five cases that show the publish gate refuses for the right reason, plus the one that passes."""
import hashlib, io, json, os, shutil, subprocess, sys, tempfile, zipfile
from pathlib import Path

GATE = str(Path(__file__).with_name("verify_publish.py"))
ZIP = "tolbaprint-catalog.zip"


def identity_key(raw_make, raw_model):
    import re
    aliases = {"hewlett-packard": "hp"}
    noise = re.compile(r"\b(series|printer)\b")
    na = re.compile(r"[^a-z0-9]+")
    m = raw_make.strip().lower()
    mk = na.sub("", aliases.get(m, m))
    mm = noise.sub("", raw_model.strip().lower()).strip()
    return mk + "|" + na.sub("", mm)


def build(dirpath, rows, profiles, tamper_zip=False, bad_manifest_line=False):
    """rows: [(make, model, mdl)], profiles: {(make, model): shard_make}"""
    makes = sorted({r[0] for r in rows})
    index = {"v": 1, "makes": makes,
             "entries": "\n".join(f"{makes.index(m)}\t{mo}\t{mdl}" for (m, mo, mdl) in rows)}
    shards = {}
    for (make, model) in profiles:
        shards.setdefault(make, {})[identity_key(make, model)] = {
            "schema": 1, "id": identity_key(make, model), "profile_rev": 1,
            "identity": {"make": make, "model": model},
            "capabilities_hint": {"technology": "laser"}, "source": {"name": "test"},
        }
    files = {"index.json": json.dumps(index).encode()}
    for make, ps in shards.items():
        files[f"shards/{make.lower()}.json"] = json.dumps(
            {"schema": 1, "make": make, "count": len(ps), "profiles": ps}).encode()

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for rel, data in files.items():
            z.writestr("catalog/" + rel, data)
        z.writestr("catalog/MANIFEST.sha256", "not self listing\n")
    zb = buf.getvalue()
    published = zb  # the hash the manifest records, taken before any tampering
    if tamper_zip:
        zb = zb[:-1] + bytes([zb[-1] ^ 0xFF])
    Path(dirpath, ZIP).write_bytes(zb)
    lines = [hashlib.sha256(data).hexdigest() + "  " + rel for rel, data in files.items()]
    lines.append(hashlib.sha256(published).hexdigest() + "  " + ZIP)
    if bad_manifest_line:
        lines.append("this line is not a hash")
    Path(dirpath, "MANIFEST.sha256").write_text("\n".join(lines) + "\n")


def run(dirpath, *extra):
    p = subprocess.run([sys.executable, GATE, dirpath, "--no-version", *extra],
                       capture_output=True, text=True)
    return p.returncode, (p.stdout + p.stderr).strip().splitlines()


CASES = []
GOOD_ROWS = [("HP", "LaserJet Pro M404", "HP LaserJet Pro M404n"), ("Epson", "XP-4100 Series", "")]
GOOD_PROFILES = [("HP", "LaserJet Pro M404"), ("Epson", "XP-4100 Series")]

CASES.append(("a consistent catalog passes", dict(rows=GOOD_ROWS, profiles=GOOD_PROFILES), ("--floor", "1"), 0, "OK:"))
CASES.append(("a flipped byte in the zip is caught", dict(rows=GOOD_ROWS, profiles=GOOD_PROFILES, tamper_zip=True),
              ("--floor", "1"), 1, "does not match the manifest line"))
CASES.append(("a profile that resolves to no identity is caught",
              dict(rows=GOOD_ROWS, profiles=GOOD_PROFILES + [("HP", "Ghost 9000")]), (), 1, "do not resolve"))
CASES.append(("two identities that collide on the app's key are caught",
              dict(rows=GOOD_ROWS + [("HP", "LaserJet Pro M404 Series", "")], profiles=GOOD_PROFILES),
              (), 1, "collide on the key"))
CASES.append(("a malformed manifest line is caught", dict(rows=GOOD_ROWS, profiles=GOOD_PROFILES, bad_manifest_line=True),
              (), 1, "malformed"))
CASES.append(("a count below the floor is caught", dict(rows=GOOD_ROWS, profiles=GOOD_PROFILES),
              ("--floor", "1000"), 1, "below the floor"))

passed = failed = 0
for name, build_args, extra, want_code, want_text in CASES:
    d = tempfile.mkdtemp()
    try:
        build(d, **build_args)
        code, out = run(d, *extra)
        ok = code == want_code and any(want_text in line for line in out)
        print(("PASS  " if ok else "FAIL  ") + name)
        if not ok:
            print("      wanted exit " + str(want_code) + " containing " + repr(want_text))
            for line in out:
                print("      " + line)
        passed += ok
        failed += not ok
    finally:
        shutil.rmtree(d)

# The shrink band needs a recorded previous count.
d = tempfile.mkdtemp()
try:
    build(d, rows=GOOD_ROWS, profiles=GOOD_PROFILES)
    Path(d, "VERSION.json").write_text(json.dumps({"identities": 6500}))
    code, out = run(d)
    ok = code == 1 and any("fell from 6500" in line for line in out)
    print(("PASS  " if ok else "FAIL  ") + "a count that falls more than the allowed share is caught")
    for line in out:
        print("      " + line)
    passed += ok
    failed += not ok
finally:
    shutil.rmtree(d)

print(f"{passed} passed, {failed} failed")
sys.exit(1 if failed else 0)
