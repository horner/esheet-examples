"""Read pinned PhenX CSV data dictionaries for reviewed, entirely coded questionnaires."""

import csv
import io
import re
from html.parser import HTMLParser
from http.cookiejar import CookieJar
from urllib.parse import urlencode
from urllib.request import HTTPCookieProcessor, Request, build_opener
from zipfile import ZipFile

from redcap import MAX_FILE_BYTES, Unsupported

FORMAT = "phenx-data-dictionary-csv"
HOST = "https://www.phenxtoolkit.org"
DOWNLOAD = HOST + "/protocols/download"
COLUMNS = [
    "VARNAME",
    "VARDESC",
    "DOCFILE",
    "TYPE",
    "UNITS",
    "MIN",
    "MAX",
    "RESOLUTION",
    "COMMENT1",
    "COMMENT2",
    "VARIABLE_SOURCE",
    "SOURCE_VARIABLE_ID",
    "VARIABLE_MAPPING",
    "UNIQUEKEY",
    "COLLINTERVAL",
    "ORDER",
]
UNSUPPORTED = [
    "UNITS",
    "MIN",
    "MAX",
    "RESOLUTION",
    "COMMENT2",
    "VARIABLE_MAPPING",
    "UNIQUEKEY",
    "COLLINTERVAL",
    "ORDER",
]


def filename(pid):
    return f"DD_{pid}_finalized.csv"


class DownloadForm(HTMLParser):
    """Extract the download form's session token and protocol ID, never persisting them."""

    def __init__(self):
        super().__init__()
        self.active = False
        self.values = {}
        self.has_csv = False

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "form":
            self.active = attrs.get("action") == "/protocols/download"
        if self.active and tag == "input":
            name, value = attrs.get("name"), attrs.get("value")
            if name in ("protocolid", "_csrfToken"):
                if name in self.values:
                    raise ValueError("duplicate control in the PhenX download form")
                self.values[name] = value
            if name == "docType[]" and value == "dd-csv":
                self.has_csv = True

    def handle_endtag(self, tag):
        if tag == "form":
            self.active = False


def download(pid):
    page = HOST + "/protocols/view/" + str(int(pid))
    opener = build_opener(HTTPCookieProcessor(CookieJar()))
    parser = DownloadForm()
    with opener.open(page, timeout=35) as response:
        parser.feed(response.read(MAX_FILE_BYTES).decode("utf-8"))
    if (
        not parser.has_csv
        or not parser.values.get("_csrfToken")
        or parser.values.get("protocolid") != str(int(pid))
    ):
        raise ValueError("official protocol page no longer offers this data dictionary")
    request = Request(
        DOWNLOAD,
        data=urlencode({**parser.values, "docType[]": "dd-csv"}).encode(),
        headers={"Referer": page, "Origin": HOST},
    )
    with opener.open(request, timeout=35) as response:
        raw = response.read(MAX_FILE_BYTES + 1)
    if len(raw) > MAX_FILE_BYTES:
        raise ValueError("oversized data dictionary download")
    with ZipFile(io.BytesIO(raw)) as archive:
        members = [m for m in archive.infolist() if not m.is_dir()]
        if (
            len(members) != 1
            or members[0].filename != filename(pid)
            or members[0].file_size > MAX_FILE_BYTES
        ):
            raise ValueError("unexpected members in the PhenX data dictionary download")
        return archive.read(members[0])


def read_dictionary(raw):
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = raw.decode("cp1252")
    reader = csv.reader(io.StringIO(text, newline=""), strict=True)
    header = next(reader, [])
    start = len(COLUMNS)
    if header[: start + 1] != [*COLUMNS, "VALUES"] or any(header[start + 1 :]):
        raise Unsupported("unrecognized PhenX data dictionary columns")
    for cells in reader:
        if len(cells) != len(header):
            raise ValueError("inconsistent number of columns in data dictionary")
        row = dict(zip(COLUMNS, (cell.strip() for cell in cells)))
        options = []
        for cell in cells[start:]:
            if not cell.strip():
                continue
            match = re.fullmatch(
                r"\s*([A-Za-z0-9_-]+)\s*=\s*(\S.*?)\s*", cell, re.DOTALL
            )
            if not match or match[1] in {o["id"] for o in options}:
                raise Unsupported("empty, duplicate or unrecognized coded response")
            options.append({"id": match[1], "value": match[2]})
        yield row, options


def visibility(comment, fields):
    if not comment:
        return []
    match = re.fullmatch(r"ASK IF Q(\d+) = ([A-Za-z0-9_-]+)", comment)
    if not match or not 1 <= int(match[1]) <= len(fields):
        raise Unsupported(f"unrecognized or forward condition: {comment}")
    target = fields[int(match[1]) - 1]
    if target["fieldType"] != "radio" or match[2] not in {
        o["id"] for o in target["options"]
    }:
        raise Unsupported(
            f"condition must refer to an existing single-choice response: {comment}"
        )
    return [
        {
            "effect": "visible",
            "logic": "AND",
            "conditions": [
                {"targetId": target["id"], "operator": "equals", "expected": match[2]}
            ],
        }
    ]


def convert(source, raw):
    pid = source["protocolId"]
    review = source["dataDictionary"]
    field_types = dict(review["fieldTypes"])
    fields, questions, names, terminal = [], [], set(), {}
    for row, options in read_dictionary(raw):
        vid, name, question = row["SOURCE_VARIABLE_ID"], row["VARNAME"], row["VARDESC"]
        if (
            not re.fullmatch("PX" + pid + r"[0-9]{6}", vid)
            or row["VARIABLE_SOURCE"] != "PhenX"
            or row["DOCFILE"] != f"DCW_{pid}.doc"
            or not re.fullmatch(r"[a-zA-Z0-9_]+", name)
            or name in names
            or not question
        ):
            raise ValueError(
                "missing, inconsistent or duplicate published variable identity"
            )
        names.add(name)
        if (
            row["TYPE"] != "encoded values"
            or any(row[k] for k in UNSUPPORTED)
            or not options
        ):
            raise Unsupported(
                f"{vid}: requires review of field type, extra metadata or values"
            )
        kind = field_types.pop(vid, None)
        if kind not in ("radio", "check"):
            raise Unsupported(
                f"{vid}: single/multiple selection must be reviewed against the protocol"
            )
        field = {"id": vid, "fieldType": kind, "question": question, "options": options}
        comment = row["COMMENT1"]
        rules = visibility(comment, questions)
        condition = rules[0]["conditions"][0] if rules else {}
        for target, skip_codes in terminal.items():
            if (
                condition.get("targetId") != target
                or condition.get("expected") in skip_codes
            ):
                raise Unsupported(
                    f"{vid}: follow-up condition conflicts with an earlier terminal choice"
                )
        if rules:
            field["rules"] = rules
        for choice in options:
            value = choice["value"]
            if re.search(r"\b(skip|go to|questions complete)\b", value, re.IGNORECASE):
                if kind != "radio" or not re.search(
                    r"\((skip to end|questions complete)\)$", value, re.IGNORECASE
                ):
                    raise Unsupported(
                        f"{vid}: unrecognized routing instruction in choice {choice['id']}"
                    )
                terminal.setdefault(vid, set()).add(choice["id"])
        field["_sourceData"] = {
            "phenx": {
                "variableId": vid,
                "dictionaryName": name,
                "originalQuestion": question,
                **({"branchingLogic": comment} if comment else {}),
            }
        }
        fields.append(field)
        questions.append(field)
    if not fields or field_types:
        raise ValueError("reviewed variable list does not exactly match the dictionary")
    for position in ("before", "after"):
        notes = review.get(position, [])
        if not isinstance(notes, list) or not all(
            isinstance(note, str) and note.strip() for note in notes
        ):
            raise ValueError("reviewed protocol instructions must be a list of texts")
        displays = [
            {
                "id": f"protocol-{position}-{i}",
                "fieldType": "display",
                "content": note,
                "_sourceData": {
                    "phenx": {"sourceSection": "PhenX protocol", "url": source["url"]}
                },
            }
            for i, note in enumerate(notes, 1)
        ]
        fields = displays + fields if position == "before" else fields + displays
    return {
        "id": "phenx-" + pid,
        "title": source["title"],
        "description": source["attribution"],
        "_sourceData": {"phenx": source},
        "pages": [{"id": "survey", "fields": fields}],
    }
