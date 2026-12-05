# Publishing the catalog

The gate runs before anything is published. It refuses unless the zip, the manifest and the index agree.

From the repository root, with the new `tolbaprint-catalog.zip` and `MANIFEST.sha256` in place:

    python3 verify_publish.py
    git add tolbaprint-catalog.zip MANIFEST.sha256 VERSION.json
    git commit -m "catalog: <identity count> identities" && git push

If the gate exits non-zero, nothing is published and the message names what disagreed. Do not push past it.

What it refuses: a manifest line that does not match the zip's own sha256; a zip entry outside `catalog/`; an entry
hash that does not match the manifest; a manifest entry with no file in the zip; an `index.json` that does not parse,
has duplicate identity ids, holds fewer than 1,000 identities, or falls more than 5% below the last published count;
a shard that does not parse; a profile id that names an identity that does not exist.

Honest limit, stated so nobody assumes otherwise: this is a procedure, not an interlock. Anyone with push access
can skip the command and push anyway. It becomes an interlock when main requires the `publish-gate` check
(Settings -> Branches -> branch protection, require status checks, disallow direct pushes). That setting belongs to
the repository owner. Until it is on, this file is a checklist, not protection.
