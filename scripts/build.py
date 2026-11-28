# /// script
# requires-python = ">=3.10"
# dependencies = ["PyYAML==6.0.3"]
# ///
"""Build the reviewed PhenX 770101 example from its pinned REDCap instrument."""

import argparse
import csv
import hashlib
import io
import json
from pathlib import Path
import sys
from urllib.request import urlopen
from zipfile import BadZipFile, ZipFile

import yaml


FORM_DIR = Path(__file__).resolve().parents[1] / "forms" / "phenx-770101"
SOURCE_ZIP = FORM_DIR / "source" / "PX770101.zip"
OUTPUT = FORM_DIR / "form.yaml"
CHOICES = "Choices, Calculations, OR Slider Labels"
FORM_NAME = "px770101_phenx_selfreported_general_health_status"
PROTOCOL = "770101"
VARIABLE = "PX770101010000"
SELF_PROXY = "[fill: your/ALIAS's]"
HEADERS = {
    "Variable / Field Name", "Form Name", "Section Header", "Field Type", "Field Label",
    CHOICES, "Field Note", "Text Validation Type OR Show Slider Number",
    "Text Validation Min", "Text Validation Max", "Identifier?",
    "Branching Logic (Show field only if...)", "Required Field?", "Custom Alignment",
    "Question Number (surveys only)", "Matrix Group Name", "Matrix Ranking?", "Field Annotation",
}


def check_digest(data, source, name):
    actual = hashlib.sha256(data).hexdigest()
    expected = source["instrumentSha256"]
    if actual != expected:
        raise ValueError(f"{name}: expected SHA-256 {expected}, got {actual}. Review the source before updating the pin.")


def read_question(archive):
    with ZipFile(io.BytesIO(archive)) as package:
        if sorted(package.namelist()) != ["AuthorID.txt", "InstrumentID.txt", "instrument.csv"]:
            raise ValueError("Unexpected ZIP members. Review the new instrument layout.")
        text = package.read("instrument.csv").decode("utf-8-sig")
    reader = csv.DictReader(io.StringIO(text, newline=""), strict=True)
    if set(reader.fieldnames or []) != HEADERS or len(reader.fieldnames) != len(HEADERS):
        raise ValueError("instrument.csv: unexpected column names or duplicate headers.")
    rows = list(reader)
    if len(rows) != 2:
        raise ValueError(f"instrument.csv: expected the record ID and one question, got {len(rows)} rows.")

    # Only these columns contribute to the selected question. New nonempty
    # metadata (including skip logic, annotations or validation) needs review.
    used = {"Variable / Field Name", "Form Name", "Field Type", "Field Label", CHOICES, "Field Note"}
    for line, row in enumerate(rows, start=2):
        if None in row or None in row.values():
            raise ValueError(f"instrument.csv row {line}: unexpected number of columns.")
        unsupported = sorted(k for k, value in row.items() if value and k not in used)
        if unsupported:
            raise ValueError(f"instrument.csv row {line}: unsupported metadata: {', '.join(unsupported)}.")
        if row["Form Name"] != FORM_NAME:
            raise ValueError(f"instrument.csv row {line}: unexpected REDCap form name.")
    record_id, question = rows
    expected_admin = {
        "Variable / Field Name": "phenx_selfreported_general_health_status_record_id",
        "Field Type": "text", "Field Label": "Record ID", "Field Note": "PX" + PROTOCOL, CHOICES: "",
    }
    if any(record_id[k] != v for k, v in expected_admin.items()):
        raise ValueError("instrument.csv row 2: cannot identify the expected administrative record ID.")
    if (question["Field Type"], question["Variable / Field Name"], question["Field Note"]) != (
        "radio", "selfreported_health_status_assessment", VARIABLE,
    ):
        raise ValueError("instrument.csv row 3: unsupported field type or unexpected variable identifier.")
    return question


def map_question(row):
    original = row["Field Label"]
    if original.count(SELF_PROXY) != 1:
        raise ValueError("instrument.csv row 3: expected the reviewed self/proxy wording.")
    options = []
    for choice in row[CHOICES].split("|"):
        code, _, label = choice.partition(",")
        if not code.strip() or not label.strip():
            raise ValueError("instrument.csv row 3: each answer must have a code and label.")
        options.append({"id": code.strip(), "value": label.strip()})
    if [o["id"] for o in options] != ["1", "2", "3", "4", "5", "7", "9"]:
        raise ValueError("instrument.csv row 3: unexpected answer codes or order for this question.")
    return {
        "id": row["Field Note"], "fieldType": "radio", "question": original.replace(SELF_PROXY, "your"),
        "options": options,
        "_sourceData": {"phenx": {
            "variableId": row["Field Note"], "redcapName": row["Variable / Field Name"],
            "originalQuestion": original,
        }},
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--check", action="store_true", help="compare form.yaml to an offline build")
    modes.add_argument("--verify-upstream", action="store_true", help="compare official ZIP to pin without writing files")
    args = parser.parse_args()
    source = json.loads((FORM_DIR / "source.json").read_text(encoding="utf-8"))
    if source["protocolId"] != PROTOCOL:
        raise ValueError("source.json: this converter is for protocol 770101.")
    archive = SOURCE_ZIP.read_bytes()
    check_digest(archive, source, str(SOURCE_ZIP))
    if args.verify_upstream:
        with urlopen(source["instrument"], timeout=30) as response:
            check_digest(response.read(), source, source["instrument"])
        print("The official ZIP matches the pinned copy.")
        return

    form = {
        "id": "phenx-" + PROTOCOL, "title": source["title"], "description": source["attribution"],
        "_sourceData": {"phenx": source},
        "pages": [{"id": "survey", "fields": [map_question(read_question(archive))]}],
    }
    output = yaml.safe_dump(form, sort_keys=False, allow_unicode=True, width=100).encode("utf-8")
    if args.check:
        if not OUTPUT.is_file() or OUTPUT.read_bytes() != output:
            raise ValueError("form.yaml is missing or stale. Run uv run --script scripts/build.py and review the diff.")
        print("form.yaml matches the pinned source.")
    else:
        OUTPUT.write_bytes(output)
        print(f"Generated {OUTPUT.relative_to(FORM_DIR.parent.parent)}")


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError, KeyError, csv.Error, BadZipFile) as exc:
        sys.exit(f"Build failed: {exc}")
