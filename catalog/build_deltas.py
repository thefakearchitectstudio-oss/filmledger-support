#!/usr/bin/env python3
"""Publish immutable change batches alongside the legacy Wikidata catalog."""
import hashlib
import json
from pathlib import Path

CATALOG = Path(__file__).parent
MANIFEST = CATALOG / "deltas-v2.json"
PARTS = CATALOG / "deltas"
MAX_PART_BYTES = 48 * 1024


def encode(doc):
    return (json.dumps(doc, ensure_ascii=False, separators=(",", ":")) + "\n").encode()


def main():
    source = json.loads((CATALOG / "recent-v1.json").read_bytes())
    previous = json.loads(MANIFEST.read_bytes()) if MANIFEST.exists() else {
        "schema": 2, "revision": 0, "chunks": []
    }
    rows = {}
    for chunk in previous["chunks"]:
        content = (PARTS / (chunk["sha256"] + ".json")).read_bytes()
        if len(content) != chunk["bytes"] or hashlib.sha256(content).hexdigest() != chunk["sha256"]:
            raise ValueError("Corrupt published catalog chunk")
        part = json.loads(content)
        if part["revision"] != chunk["revision"]:
            raise ValueError("Mismatched published catalog revision")
        rows.update((row["imdb"], row) for row in part["movies"])

    changed = [row for row in source["movies"] if rows.get(row["imdb"]) != row]
    if not changed:
        print("No catalog records changed")
        return
    revision = source["revision"]
    if revision <= previous["revision"]:
        raise ValueError("Changed records need a new revision")
    PARTS.mkdir(exist_ok=True)

    def publish(batch):
        blob = encode({"schema": 1, "revision": revision, "movies": batch})
        if len(blob) > MAX_PART_BYTES:
            raise ValueError("A catalog chunk exceeds the size limit")
        digest = hashlib.sha256(blob).hexdigest()
        (PARTS / (digest + ".json")).write_bytes(blob)
        previous["chunks"].append({"revision": revision, "sha256": digest, "bytes": len(blob)})

    batch = []
    size = len(encode({"schema": 1, "revision": revision, "movies": []}))
    for row in changed:
        row_size = len(encode(row))
        if batch and size + row_size > MAX_PART_BYTES:
            publish(batch)
            batch = []
            size = len(encode({"schema": 1, "revision": revision, "movies": []}))
        batch.append(row)
        size += row_size
    if batch:
        publish(batch)
    previous["revision"] = revision
    temporary = MANIFEST.with_suffix(".new")
    temporary.write_bytes(encode(previous))
    temporary.replace(MANIFEST)
    print(f"Published {len(changed)} changed records in revision {revision}")


if __name__ == "__main__":
    main()
