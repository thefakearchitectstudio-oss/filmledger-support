#!/usr/bin/env python3
"""Publish a small cumulative CC0 film index from Wikidata."""
import argparse
import datetime as dt
import json
import re
import subprocess
import unicodedata
from collections import defaultdict
from pathlib import Path

OUT = Path(__file__).with_name("recent-v1.json")
UA = "FilmLedgerCatalog/1.0 (https://thefakearchitectstudio-oss.github.io/filmledger-support/)"
ENDPOINT = "https://query.wikidata.org/sparql"
IMDB = re.compile(r"tt[0-9]{7,12}\Z")
WORK = re.compile(r"Q[0-9]{1,12}\Z")
HAN = re.compile(r"[\u3400-\u9fff]")
UTC = dt.timezone.utc

def sparql(text):
    result = subprocess.run([
        "curl", "-fsSG", "--max-time", "35", "--user-agent", UA,
        "--data-urlencode", "query=" + text, "--data-urlencode", "format=json", ENDPOINT
    ], capture_output=True, timeout=38)
    if result.returncode:
        raise RuntimeError(result.stderr.decode("utf-8", errors="replace").strip())
    return json.loads(result.stdout)["results"]["bindings"]

def value(row, field):
    return row.get(field, {}).get("value", "")

def format_date(stamp):
    return stamp.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")

def window_query(field, start, end):
    return f"""
      SELECT DISTINCT ?film WHERE {{
        ?film {field} ?stamp . hint:Prior hint:rangeSafe true .
        FILTER(?stamp >= "{format_date(start)}"^^xsd:dateTime &&
               ?stamp < "{format_date(end)}"^^xsd:dateTime)
        ?film wdt:P31 wd:Q11424 ; wdt:P345 ?imdb .
      }} LIMIT 1800
    """

def subjects(field, start, end, depth=0):
    result = sparql(window_query(field, start, end))
    if len(result) >= 1800:
        if depth >= 3:
            raise RuntimeError("Wikidata result exceeds the bounded update window")
        half = start + (end - start) / 2
        return subjects(field, start, half, depth + 1) | subjects(field, half, end, depth + 1)
    qids = {value(row, "film").split("/")[-1] for row in result}
    return {q for q in qids if WORK.fullmatch(q)}

def labels(ids):
    result = subprocess.run([
        "curl", "-fsSG", "--max-time", "25", "--user-agent", UA,
        "--data-urlencode", "action=wbgetentities", "--data-urlencode", "ids=" + "|".join(ids),
        "--data-urlencode", "props=labels|claims", "--data-urlencode", "languages=en|zh|zh-hans|zh-cn",
        "--data-urlencode", "format=json", "https://www.wikidata.org/w/api.php"
    ], capture_output=True, timeout=28)
    if result.returncode:
        raise RuntimeError(result.stderr.decode("utf-8", errors="replace").strip())
    payload = json.loads(result.stdout)
    if payload.get("error"):
        raise RuntimeError("Wikidata returned an entity API error")
    output = []
    def statements(entity, key):
        claims = [claim for claim in entity.get("claims", {}).get(key, []) if claim.get("rank") != "deprecated"]
        best = [claim for claim in claims if claim.get("rank") == "preferred"] or claims
        return [claim.get("mainsnak", {}).get("datavalue", {}).get("value") for claim in best]
    for work, entity in payload.get("entities", {}).items():
        imdbs = {v for v in statements(entity, "P345") if isinstance(v, str) and IMDB.fullmatch(v)}
        if len(imdbs) != 1:
            continue
        years = [v.get("time", "")[1:5] for v in statements(entity, "P577") if isinstance(v, dict) and v.get("precision", 0) >= 9]
        text = entity.get("labels", {})
        for year in years:
            output.append({
                "film": {"value": "https://www.wikidata.org/entity/" + work},
                "imdb": {"value": next(iter(imdbs))}, "year": {"value": year},
                "en": text.get("en", {}), "zh": text.get("zh", {}),
                "hans": text.get("zh-hans", {}), "cn": text.get("zh-cn", {})
            })
    return output

def clean(raw, is_chinese):
    title = " ".join(unicodedata.normalize("NFKC", raw).split())
    if not title or len(title) > 160 or WORK.fullmatch(title) or bool(HAN.search(title)) != is_chinese:
        return None
    if any(unicodedata.category(ch) in {"Cc", "Cf", "Cs"} for ch in title):
        return None
    return title

def normalize(result):
    by_work = defaultdict(list)
    for row in result:
        work = value(row, "film").split("/")[-1]
        imdb = value(row, "imdb")
        year = value(row, "year")
        if WORK.fullmatch(work) and IMDB.fullmatch(imdb) and year.isdecimal() and 1870 <= int(year) <= 2200:
            by_work[work].append(row)
    seen = defaultdict(list)
    for work, rows in by_work.items():
        ids = {value(row, "imdb") for row in rows}
        if len(ids) != 1:
            continue
        imdb = next(iter(ids))
        first = rows[0]
        zh = next((title for field in ("cn", "hans", "zh") if (title := clean(value(first, field), True))), None)
        en = clean(value(first, "en"), False)
        if zh or en:
            seen[imdb].append({"imdb": imdb, "work": work, "chinese": zh, "english": en,
                               "year": min(int(value(row, "year")) for row in rows)})
    return {imdb: rows[0] for imdb, rows in seen.items() if len(rows) == 1}

def publish(args):
    now = dt.datetime.now(UTC)
    existing = json.loads(OUT.read_text()) if OUT.exists() else {}
    prior = {row["imdb"]: row for row in existing.get("movies", [])}
    midnight = now.replace(hour=0, minute=0, second=0, microsecond=0)
    release_ids = subjects("wdt:P577", midnight - dt.timedelta(days=35), midnight + dt.timedelta(days=9))
    if not release_ids:
        raise RuntimeError("Wikidata returned no releases")
    last = dt.datetime.fromtimestamp(existing.get("changedThrough") or int(now.timestamp()) - 7200, UTC)
    changed_through = existing.get("changedThrough", 0)
    try:
        releases_changed = subjects("schema:dateModified", max(last - dt.timedelta(minutes=35), now - dt.timedelta(days=2)), now)
        changed_through = int(now.timestamp())
    except (subprocess.SubprocessError, RuntimeError) as e:
        if not args.release_only_fallback:
            raise
        print(f"Modified-film feed temporarily unavailable: {e}")
        releases_changed = set()
    ids = sorted(release_ids | releases_changed)
    rows = []
    for start in range(0, len(ids), 45):
        rows.extend(labels(ids[start:start + 45]))
    entries = normalize(rows)
    if not entries:
        raise RuntimeError("No usable film records")
    by_work = {row["work"]: imdb for imdb, row in prior.items()}
    stamp = int(now.timestamp())
    latest = existing.get("lastUpdated", {})
    for imdb, row in entries.items():
        if imdb in prior and prior[imdb]["work"] != row["work"]:
            continue
        if row["work"] in by_work and by_work[row["work"]] != imdb:
            continue
        if imdb in prior:
            row["chinese"] = row["chinese"] or prior[imdb]["chinese"]
            row["english"] = row["english"] or prior[imdb]["english"]
        if row != prior.get(imdb):
            latest[imdb] = stamp
        prior[imdb] = row
        by_work[row["work"]] = imdb
    ordered = sorted(prior.values(), key=lambda row: (
        row["work"] in release_ids, latest.get(row["imdb"], existing.get("revision", stamp)), row["imdb"]
    ), reverse=True)
    records = sorted(ordered[:10000], key=lambda row: row["imdb"])
    version = max(stamp, existing.get("revision", 0) + 1) if records != existing.get("movies") else existing["revision"]
    doc = {"schema": 1, "revision": version, "changedThrough": changed_through, "source": "Wikidata CC0",
           "movies": records, "lastUpdated": {row["imdb"]: latest.get(row["imdb"], existing.get("revision", stamp))
                                              for row in records}}
    text = json.dumps(doc, ensure_ascii=False, separators=(",", ":")) + "\n"
    while len(text.encode()) > 3000000:
        ordered = ordered[:len(doc["movies"]) - 1000]
        doc["movies"] = sorted(ordered, key=lambda row: row["imdb"])
        doc["lastUpdated"] = {row["imdb"]: doc["lastUpdated"][row["imdb"]] for row in doc["movies"]}
        doc["revision"] = max(stamp, existing.get("revision", 0) + 1)
        text = json.dumps(doc, ensure_ascii=False, separators=(",", ":")) + "\n"
    if not OUT.exists() or OUT.read_text() != text:
        temporary = OUT.with_suffix(".new")
        temporary.write_text(text, encoding="utf-8")
        temporary.replace(OUT)
    print(f"{len(doc['movies'])} verified records; revision {doc['revision']}; {len(releases_changed)} updated films checked")

if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--release-only-fallback", action="store_true")
    publish(parser.parse_args())
