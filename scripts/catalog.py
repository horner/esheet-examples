#!/usr/bin/env python3
"""Build the public PhenX directory. The default and --check are offline."""
import argparse
import csv
import hashlib
from html.parser import HTMLParser
import io
import json
from pathlib import Path
import re
import sys
from urllib.parse import urlsplit
from urllib.request import Request, urlopen


ROOT = Path(__file__).resolve().parents[1]
CATALOG = ROOT / "catalog"
SOURCES = CATALOG / "sources"
HOST = "https://www.phenxtoolkit.org"
URLS = {
    "protocols": HOST + "/protocols",
    "available": HOST + "/protocols?avail%5B%5D=1",
    "limited": HOST + "/protocols?avail%5B%5D=2",
    "redcap": HOST + "/resources/redcap",
}
COLUMNS = ["id", "title", "url", "kind", "groupName", "groupUrl", "sourceName", "availability"]
GROUPS = {"domains": "domain", "collections": "collection", "sub-collections": "subcollection"}
ATTRIBUTION = ("The Web-based PhenX Toolkit currently receives funding from the National Institutes of Health; "
               "official current and archived versions of the PhenX Toolkit are available at www.phenxtoolkit.org.")


def require(condition, message):
    if not condition:
        raise ValueError(message)


def json_bytes(value):
    return (json.dumps(value, ensure_ascii=False, indent=2) + "\n").encode()


def sha256(content):
    return hashlib.sha256(content).hexdigest()


class Listing(HTMLParser):
    """Read only browse-table metadata. Never fetch individual protocols here."""
    def __init__(self):
        super().__init__()
        self.rows = {}
        self.row = None
        self.anchor = None
        self.in_source = False
        self.protocol_id = None
        self.links = []
        self.source = []

    def handle_starttag(self, tag, attributes):
        attrs = dict(attributes)
        if tag == "tr":
            self.row = True
            self.protocol_id, self.links, self.source = None, [], []
        if self.row is None:
            return
        if tag == "input" and "input-checkbox-protocol" in attrs.get("class", "").split():
            self.protocol_id = attrs.get("value", "")
        if tag == "a":
            self.anchor = [urlsplit(attrs.get("href", "")).path, ""]
        if tag == "small":
            self.in_source = True

    def handle_data(self, text):
        if self.anchor is not None:
            self.anchor[1] += text
        if self.in_source:
            self.source.append(text)

    def handle_endtag(self, tag):
        if tag == "a" and self.anchor is not None:
            self.links.append(self.anchor)
            self.anchor = None
        if tag == "small":
            self.in_source = False
        if tag != "tr" or self.row is None:
            return
        self.row = None
        if self.protocol_id is None:
            return
        raw_id = self.protocol_id
        require(re.fullmatch(r"[0-9]{1,6}", raw_id), "Invalid protocol ID in listing")
        key = raw_id.zfill(6)
        require(key not in self.rows, f"Duplicate listing row for {key}")
        links = [(u, " ".join(t.split())) for u, t in self.links
                 if re.fullmatch(r"/(?:protocols|domains|sub-collections|collections)/view/[0-9]+", u)]
        require(len(links) == 2, f"Unrecognized title or group links for {key}")
        (url, title), (group_url, group_name) = links
        require(url == "/protocols/view/" + raw_id and title and group_name, f"Incomplete metadata for {key}")
        kind = GROUPS[group_url.split("/")[1]]
        self.rows[key] = dict(zip(COLUMNS[:7], (
            key, title, HOST + url, kind, group_name, HOST + group_url, " ".join("".join(self.source).split()),
        )))


def parse_snapshots(pages):
    releases = set()
    for name, page in pages.items():
        match = re.search(r">\s*([A-Z][a-z]+ \d{1,2}, \d{4}, Ver \d+(?:\.\d+)*)\s*<", page)
        require(match, f"Missing official release footer on {name}")
        releases.add(match[1])
    require(len(releases) == 1, "The official indexes have different release dates. Retry the snapshot.")
    lists = {}
    for key in ["protocols", "available", "limited"]:
        parser = Listing()
        parser.feed(pages[key])
        parser.close()
        lists[key] = parser.rows
        require(lists[key], f"Empty {key} table")
    all_ids, available, limited = (set(lists[k]) for k in ["protocols", "available", "limited"])
    require(not available & limited and all_ids == available | limited, "Availability partitions do not match the listing")
    for facet, ids in (("Available", available), ("Limited Availability", limited)):
        count = re.search(r">\s*" + re.escape(facet) + r"\s+\(([0-9,]+)\)\s*</label>", pages["protocols"])
        require(count and int(count[1].replace(",", "")) == len(ids), f"Count mismatch for {facet}")
    listing = io.StringIO(newline="")
    writer = csv.DictWriter(listing, fieldnames=COLUMNS, delimiter="\t", lineterminator="\n")
    writer.writeheader()
    for key in sorted(all_ids):
        writer.writerow({**lists["protocols"][key], "availability": "limited" if key in limited else "available"})

    candidates = re.findall(r'href=["\']([^"\']*/redcap_zip/[^"\']+)["\']', pages["redcap"], re.I)
    zips = {}
    for link in candidates:
        match = re.fullmatch(r"/toolkit_content/redcap_zip/PX([0-9]{6})\.zip", link)
        require(match, "Unrecognized instrument URL in REDCap index")
        key = match[1]
        require(key not in zips and key in all_ids, f"Duplicate or unlisted REDCap entry {key}")
        zips[key] = HOST + link
    require(zips, "No REDCap download links detected")
    zip_index = "".join(f"{k}\t{zips[k]}\n" for k in sorted(zips))
    snapshots = {"protocols.tsv": listing.getvalue().encode(), "redcap.tsv": zip_index.encode()}
    metadata = {
        "toolkitRelease": releases.pop(), "officialIndexes": URLS,
        "sha256": {name: sha256(content) for name, content in snapshots.items()},
    }
    snapshots["release.json"] = json_bytes(metadata)
    return snapshots


def upstream():
    pages = {}
    for name, url in URLS.items():
        request = Request(url, headers={"User-Agent": "eSheet-examples PhenX catalog refresh"})
        with urlopen(request, timeout=35) as response:
            pages[name] = response.read().decode("utf-8")
    return parse_snapshots(pages)


def read_inputs(inputs):
    meta = json.loads(inputs["release.json"])
    require(meta["officialIndexes"] == URLS, "Unexpected catalog source URLs")
    read = {}
    for name in ["protocols.tsv", "redcap.tsv"]:
        content = inputs[name]
        require(sha256(content) == meta["sha256"][name], f"{name} differs from pinned SHA-256")
        read[name] = io.StringIO(content.decode("utf-8"), newline="")
    listing = csv.DictReader(read["protocols.tsv"], delimiter="\t")
    require(listing.fieldnames == COLUMNS, "Unexpected listing columns")
    return meta, list(listing), dict(csv.reader(read["redcap.tsv"], delimiter="\t"))


def instrument_rights(record, groups, reviews):
    key = record["id"]
    if key in reviews:
        evidence = groups[reviews[key]]
        category = evidence.get("status", "reviewed")
        require(category in ("reviewed", "restricted"), f"Unknown rights classification for {key}")
        require(category == "restricted" or record["availability"] == "available",
                f"{key} is both limited and marked reviewed; resolve before publishing")
        return {"status": category, "evidence": {k: v for k, v in evidence.items() if k != "status"}}
    if record["availability"] == "limited":
        return {"status": "restricted", "evidenceUrl": URLS["limited"]}
    return {"status": "unreviewed"}


def build_catalog(inputs, check_status=False):
    meta, listing, zip_index = read_inputs(inputs)
    review = json.loads((CATALOG / "rights.json").read_bytes())
    reviews = {}
    for group, evidence in review.items():
        for key in evidence["protocolIds"]:
            require(key not in reviews, f"{key} has multiple rights entries")
            reviews[key] = group
    evidence_groups = {k: {n: v for n, v in info.items() if n != "protocolIds"} for k, info in review.items()}
    ids = [r["id"] for r in listing]
    require(ids == sorted(set(ids)), "Protocol IDs must be unique and sorted")
    require(set(reviews) <= set(ids) and set(zip_index) <= set(ids), "Unknown protocol ID in ancillary source")
    form_dirs = {p.parent.name.removeprefix("phenx-"): p.parent
                 for p in (ROOT / "forms").glob("phenx-*/form.yaml")}
    require(set(form_dirs) <= set(ids), "A published form belongs to an unknown protocol")
    if check_status:
        statuses = json.loads((CATALOG / "build-status.json").read_bytes())
        require(set(statuses) <= set(ids), "The conversion report contains an unknown protocol ID")
        require(not set(statuses) & set(form_dirs), "Published forms still appear in the conversion report")
    records = []
    for r in listing:
        key = r["id"]
        rights = instrument_rights(r, evidence_groups, reviews)
        form = None
        codes = {}
        if key in form_dirs:
            path = form_dirs[key]
            require(rights["status"] != "restricted", f"{key} has limited access or special source terms but a published form")
            source = json.loads((path / "source.json").read_bytes())
            require(source["protocolId"] == key and (path / "NOTICE.md").is_file(), f"Missing provenance for {key}")
            require(source.get("originalRightsUrl") and source.get("originalRights"), f"Missing rights evidence for {key}")
            form = (path / "form.yaml").relative_to(ROOT).as_posix()
            evidence = rights.get("evidence", {"basis": source["originalRights"], "url": source["originalRightsUrl"]})
            rights = {"status": "reviewed", "evidence": {**evidence,
                "sourceManifest": (path / "source.json").relative_to(ROOT).as_posix(),
                "notice": (path / "NOTICE.md").relative_to(ROOT).as_posix(),
            }}
            for terminology, pattern in (("loinc", r"[0-9]+-[0-9]"), ("hpo", r"HP:[0-9]{7}")):
                if terminology in source:
                    values = source[terminology]
                    require(isinstance(values, list) and all(isinstance(v, str) and re.fullmatch(pattern, v) for v in values),
                            f"Invalid {terminology} references in {key}")
                    codes[terminology] = values
        records.append({
            "id": key, "title": r["title"], "url": r["url"],
            "listedUnder": {"kind": r["kind"], "name": r["groupName"], "url": r["groupUrl"]},
            "sourceName": r["sourceName"] or None, "availability": r["availability"],
            "redcapUrl": zip_index.get(key), "redistribution": rights, "formPath": form, **codes,
        })
    return json_bytes({
        "schemaVersion": 1, "toolkitRelease": meta["toolkitRelease"], "sources": meta["officialIndexes"],
        "license": "https://creativecommons.org/licenses/by/4.0/", "attribution": ATTRIBUTION,
        "protocols": records,
    })


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--check", action="store_true", help="verify the offline build against the checked-in directory")
    mode.add_argument("--verify-upstream", action="store_true", help="compare normalized official browse indexes with the pinned inputs")
    mode.add_argument("--refresh", action="store_true", help="refresh the pinned metadata from the four official indexes and rebuild")
    args = parser.parse_args()
    if args.refresh or args.verify_upstream:
        inputs = upstream()
        if args.verify_upstream:
            for name, normalized in inputs.items():
                require(normalized == (SOURCES / name).read_bytes(), f"{name} differs upstream; review a refresh")
            print("Official browse metadata matches the pinned snapshot.")
            return
    else:
        inputs = {name: (SOURCES / name).read_bytes() for name in ["release.json", "protocols.tsv", "redcap.tsv"]}
    output = CATALOG / "phenx.json"
    data = build_catalog(inputs, check_status=args.check)
    if args.check:
        require(output.is_file() and output.read_bytes() == data, "catalog/phenx.json is stale; run python3 scripts/catalog.py")
        print("The PhenX directory matches the pinned sources and published forms.")
    else:
        if args.refresh:
            for name, content in inputs.items():
                (SOURCES / name).write_bytes(content)
        output.write_bytes(data)
        print("Wrote catalog/phenx.json")


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, KeyError, csv.Error) as error:
        sys.exit(f"Catalog build failed: {error}")
