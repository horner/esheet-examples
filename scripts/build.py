# /// script
# requires-python = ">=3.10"
# dependencies = ["PyYAML==6.0.3"]
# ///
"""Build native eSheet YAML from locally pinned, rights-reviewed PhenX questionnaire packages."""

import argparse
import csv
import hashlib
import json
import re
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.request import urlopen
from zipfile import BadZipFile

import phenx_dd
import yaml
from redcap import MAX_FILE_BYTES, Unsupported, convert, read_rows

FORMS = Path(__file__).resolve().parents[1] / "forms"
SOURCE_KEYS = (
    "title",
    "url",
    "doi",
    "originalSource",
    "originalRights",
    "originalRightsUrl",
    "license",
    "attribution",
)


class Stale(ValueError):
    """The committed artifact disagrees with the current inputs."""


class FormDumper(yaml.SafeDumper):
    """Quote numeric-looking source strings for YAML 1.1 and 1.2 readers."""


def represent_string(dumper, value):
    style = "'" if re.match(r"^[+-]?(?:[0-9]|\.[0-9])", value) else None
    return dumper.represent_scalar("tag:yaml.org,2002:str", value, style=style)


FormDumper.add_representer(str, represent_string)


def load_source(directory):
    source = json.loads((directory / "source.json").read_text(encoding="utf-8"))
    if not isinstance(source, dict):
        raise TypeError("source.json must be an object")
    pid = directory.name.removeprefix("phenx-")
    if not re.fullmatch(r"[0-9]{6}", pid) or source.get("protocolId") != pid:
        raise ValueError(
            "source.json protocolId must match its six-digit directory suffix"
        )
    if any(
        not isinstance(source.get(k), str) or not source[k].strip() for k in SOURCE_KEYS
    ):
        raise ValueError(
            "source.json is missing protocol, attribution or original rights evidence"
        )
    if not isinstance(source.get("adaptations"), list) or not all(
        isinstance(x, str) and x.strip() for x in source["adaptations"]
    ):
        raise ValueError(
            "source.json adaptations must be a list of change descriptions"
        )
    if not re.fullmatch(r"[a-f0-9]{64}", str(source.get("instrumentSha256", ""))):
        raise ValueError("missing or invalid instrument SHA-256")
    source_format = source.get("sourceFormat", "redcap-zip")
    if source_format == "redcap-zip":
        expected_url = (
            f"https://www.phenxtoolkit.org/toolkit_content/redcap_zip/PX{pid}.zip"
        )
    elif source_format == phenx_dd.FORMAT:
        expected_url = phenx_dd.DOWNLOAD
        if source.get("url") != phenx_dd.HOST + "/protocols/view/" + str(int(pid)):
            raise ValueError("unexpected data dictionary protocol URL")
    else:
        raise Unsupported(f"unknown source format: {source_format}")
    if source.get("instrument") != expected_url:
        raise ValueError(
            "instrument URL must match the official download for its format"
        )
    return source


def check_digest(data, source):
    actual = hashlib.sha256(data).hexdigest()
    if actual != source["instrumentSha256"]:
        raise ValueError(f"source digest differs from pin: {actual}")


def build_one(directory, *, check=False, verify_upstream=False):
    source = load_source(directory)
    pid = source["protocolId"]
    is_dictionary = source.get("sourceFormat") == phenx_dd.FORMAT
    filename = phenx_dd.filename(pid) if is_dictionary else f"PX{pid}.zip"
    package = directory / "source" / filename
    if package.stat().st_size > MAX_FILE_BYTES:
        raise Unsupported("oversized source file")
    raw = package.read_bytes()
    check_digest(raw, source)
    if verify_upstream:
        if is_dictionary:
            check_digest(phenx_dd.download(pid), source)
        else:
            with urlopen(source["instrument"], timeout=30) as response:
                check_digest(response.read(MAX_FILE_BYTES + 1), source)
        return "verified upstream"
    form = (
        phenx_dd.convert(source, raw)
        if is_dictionary
        else convert(source, read_rows(raw))
    )
    output = yaml.dump(
        form, Dumper=FormDumper, sort_keys=False, allow_unicode=True, width=100
    ).encode("utf-8")
    target = directory / "form.yaml"
    if check:
        if not target.is_file() or target.read_bytes() != output:
            raise Stale("form.yaml is missing or stale; rebuild and review the diff")
        return "matches pinned source"
    with TemporaryDirectory(dir=directory) as temp:
        staged = Path(temp) / "form.yaml"
        staged.write_bytes(output)
        staged.replace(target)
    return "generated"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--only",
        action="append",
        metavar="ID",
        help="build just this six-digit ID (repeatable)",
    )
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument(
        "--check", action="store_true", help="check every output without changing it"
    )
    modes.add_argument(
        "--verify-upstream",
        action="store_true",
        help="verify official instrument files against local pins without writing",
    )
    args = parser.parse_args()
    if args.only and any(not re.fullmatch(r"[0-9]{6}", pid) for pid in args.only):
        parser.error("--only takes a six-digit PhenX protocol ID")
    targets = (
        [FORMS / ("phenx-" + pid) for pid in sorted(set(args.only))]
        if args.only
        else sorted(d for d in FORMS.glob("phenx-*") if d.is_dir())
    )
    if not targets:
        parser.error("no local PhenX packages found")
    failed = 0
    for directory in targets:
        try:
            result = build_one(
                directory, check=args.check, verify_upstream=args.verify_upstream
            )
        except (ValueError, KeyError, TypeError, OSError, csv.Error, BadZipFile) as exc:
            category = (
                "unsupported"
                if isinstance(exc, Unsupported)
                else "stale"
                if isinstance(exc, Stale)
                else "invalid"
            )
            print(f"{directory.name}: {category}: {exc}", file=sys.stderr)
            failed += 1
        else:
            print(f"{directory.name}: {result}")
    print(f"{len(targets) - failed} of {len(targets)} package(s) passed.")
    return int(failed > 0)


if __name__ == "__main__":
    sys.exit(main())
