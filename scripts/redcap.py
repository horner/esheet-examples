"""Convert the supported, declarative subset of English REDCap instrument packages."""

import csv
import io
import math
import re
from html.parser import HTMLParser
from sys import float_info
from zipfile import ZipFile


class Unsupported(ValueError):
    """A recognized package feature does not have a faithful native mapping."""


NAME = "Variable / Field Name"
FORM = "Form Name"
SECTION = "Section Header"
TYPE = "Field Type"
LABEL = "Field Label"
CHOICES = "Choices, Calculations, OR Slider Labels"
NOTE = "Field Note"
VALIDATION = "Text Validation Type OR Show Slider Number"
MINIMUM = "Text Validation Min"
MAXIMUM = "Text Validation Max"
BRANCH = "Branching Logic (Show field only if...)"
REQUIRED = "Required Field?"
NUMBER = "Question Number (surveys only)"
HEADERS = {
    NAME,
    FORM,
    SECTION,
    TYPE,
    LABEL,
    CHOICES,
    NOTE,
    VALIDATION,
    MINIMUM,
    MAXIMUM,
    BRANCH,
    REQUIRED,
    NUMBER,
    "Identifier?",
    "Custom Alignment",
    "Matrix Group Name",
    "Matrix Ranking?",
    "Field Annotation",
}
UNSUPPORTED_COLUMNS = {
    "Identifier?",
    "Custom Alignment",
    "Matrix Ranking?",
    "Field Annotation",
}
NATIVE = {
    "text": "text",
    "notes": "longtext",
    "descriptive": "display",
    "radio": "radio",
    "dropdown": "dropdown",
    "checkbox": "check",
    "yesno": "radio",
    "truefalse": "radio",
}
CHOICE_TYPES = {"radio", "dropdown", "check"}
FIELD_NAME = r"[A-Za-z][A-Za-z0-9_-]*"
VARIABLE_ID = re.compile(r"\bPX[0-9]{12}\b")
# Only literal comparisons; no REDCap functions, arbitrary expressions or JS.
COMPARISON = re.compile(
    rf"""\s*\[({FIELD_NAME})(?:\(([\w.-]+)\))?\]\s*(!=|<>|=|>)\s*(?:(['"])([^'"]*)\4|(-?[0-9]+(?:\.[0-9]+)?))\s*"""
)
MAX_FILE_BYTES = 8 * 1024 * 1024


class LayoutText(HTMLParser):
    """Read neutral REDCap layout tags without executing markup or losing linked content."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.stack = []
        self.parts = []

    def handle_starttag(self, tag, attrs):
        permitted = {
            ("div", "class", "rich-text-field-label"),
            ("p", "style", "text-autospace: none;"),
            ("span", "style", "font-weight: normal;"),
        }
        if tag not in {"p", "div", "span", "br"} or any(
            (tag, k, v) not in permitted for k, v in attrs
        ):
            raise Unsupported(
                "HTML, embedded content or non-neutral formatting requires review"
            )
        if tag == "br":
            self.parts.append("\n")
        else:
            self.stack.append(tag)
            if tag in {"div", "p"}:
                self.parts.append("\n")

    def handle_startendtag(self, tag, attrs):
        if tag != "br":
            raise Unsupported("unexpected empty HTML element")
        self.handle_starttag(tag, attrs)

    def handle_endtag(self, tag):
        if not self.stack or self.stack.pop() != tag:
            raise Unsupported("unbalanced HTML in instrument")
        if tag in {"p", "div"}:
            self.parts.append("\n")

    def handle_data(self, data):
        self.parts.append(data)

    def handle_comment(self, data):
        raise Unsupported("HTML comments require review")

    def handle_decl(self, decl):
        raise Unsupported("HTML declarations require review")

    def handle_pi(self, data):
        raise Unsupported("HTML processing instructions require review")


def read_rows(archive):
    with ZipFile(io.BytesIO(archive)) as package:
        members = package.infolist()
        names = [member.filename for member in members]
        if len(names) != len(set(names)):
            raise ValueError("duplicate ZIP entries")
        if "instrument.csv" not in names:
            raise Unsupported("expected instrument.csv")
        extras = set(names) - {
            "instrument.csv",
            "AuthorID.txt",
            "InstrumentID.txt",
            "OriginID.txt",
        }
        if extras:
            raise Unsupported(
                "additional ZIP content requires review: " + ", ".join(sorted(extras))
            )
        member = package.getinfo("instrument.csv")
        if member.file_size > MAX_FILE_BYTES or member.flag_bits & 1:
            raise Unsupported("oversized or encrypted instrument.csv")
        raw = package.read(member)
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        # Legacy REDCap exports include Windows-1252 trademark/quotation marks.
        text = raw.decode("cp1252")
    reader = csv.DictReader(io.StringIO(text, newline=""), strict=True)
    headers = reader.fieldnames or []
    if not HEADERS.issubset(headers) or len(headers) != len(set(headers)):
        raise ValueError("missing or duplicate instrument.csv columns")
    rows = []
    for row in reader:
        if None in row or None in row.values():
            raise ValueError(f"line {reader.line_num}: incorrect column count")
        unsupported = [
            k
            for k, value in row.items()
            if value.strip() and (k not in HEADERS or k in UNSUPPORTED_COLUMNS)
        ]
        if unsupported:
            raise Unsupported(
                f"{row[NAME]}: unsupported REDCap columns: {', '.join(unsupported)}"
            )
        rows.append({k: v.strip() for k, v in row.items()})
    if len(rows) < 2:
        raise ValueError(
            "expected an administrative record and at least one instrument row"
        )
    return rows


def plain_text(value, names, *, display=False):
    # Preserve analyst-facing wording, including ordinary bracketed interview prompts.
    # Dynamic REDCap piping and eSheet display interpolation must never become literal
    # instructions or executable expressions in an imported questionnaire.
    if re.search(r"<[a-z/!?]", value, re.IGNORECASE):
        parser = LayoutText()
        parser.feed(value)
        parser.close()
        if parser.stack:
            raise Unsupported("unclosed HTML in instrument")
        value = "\n".join(
            line.strip() for line in "".join(parser.parts).splitlines() if line.strip()
        )
    if "[[" in value or (display and re.search(r"<[^>]+>", value)):
        raise Unsupported("display expression requires review")
    for match in re.finditer(r"\[([^\[\]]+)\]", value):
        ref = match[1]
        if (
            ref.lower() in names
            or (re.match(r"[a-z][a-z0-9_]*:", ref) and not ref.startswith("fill:"))
            or re.fullmatch(r"[a-z]+(?:-[a-z]+)+", ref)
        ):
            raise Unsupported("dynamic REDCap field reference requires review")
    return re.sub(r"\r+\n|\r", "\n", value)


def choices(raw, names):
    options = []
    seen = set()
    for pair in raw.split("|"):
        code, separator, label = pair.partition(",")
        code, label = code.strip(), label.strip()
        if not separator or not code or code in seen or not label:
            raise Unsupported("missing or duplicate choice code/label")
        options.append({"id": code, "value": plain_text(label, names)})
        seen.add(code)
    return options


def apply_validation(row, field):
    validation, low, high = row[VALIDATION], row[MINIMUM], row[MAXIMUM]
    if not (validation or low or high):
        return
    if row[TYPE] != "text" or validation != "number":
        raise Unsupported(
            f"validation {validation!r} has no implemented native equivalent"
        )
    field["inputType"] = "number"
    validators = [{"type": "number"}]
    if low or high:
        # eSheet's inclusive validator takes two endpoints. Browser number inputs
        # accept finite IEEE-754 doubles, so their extremes leave a side open.
        bounds = [
            float(low) if low else -float_info.max,
            float(high) if high else float_info.max,
        ]
        if not all(math.isfinite(n) for n in bounds) or bounds[0] > bounds[1]:
            raise ValueError("invalid numeric range")
        limit = {"type": "numberBetween", "params": bounds}
        if not high:
            limit["message"] = f"Enter a number greater than or equal to {low}."
        elif not low:
            limit["message"] = f"Enter a number less than or equal to {high}."
        validators.append(limit)
    field["validators"] = validators


def branch_rule(expression, previous):
    conditions, operators = [], set()
    rest = expression
    while rest:
        match = COMPARISON.match(rest)
        if not match:
            raise Unsupported(f"unsupported branch: {expression}")
        name, check_code, operator, _, quoted, number = match.groups()
        expected = quoted if quoted is not None else number
        if name.lower() not in previous:
            raise Unsupported(
                f"branch references unknown, later or administrative field {name!r}"
            )
        target = previous[name.lower()]
        codes = {item["id"] for item in target.get("options", [])}
        positive = operator == "="
        if operator == ">":
            if check_code or target.get("inputType") != "number" or not re.fullmatch(r"-?[0-9]+(?:\.[0-9]+)?", expected):
                raise Unsupported("greater-than branches require a numeric field and numeric threshold")
            operator = "greaterThan"
        elif target["fieldType"] == "check":
            if check_code not in codes or (expected, positive) not in {
                ("1", True),
                ("0", False),
            }:
                raise Unsupported(
                    "only checks for a selected checkbox option are supported"
                )
            operator, expected = "includes", check_code
        elif check_code or target["fieldType"] not in {
            "radio",
            "dropdown",
            "text",
            "longtext",
        }:
            raise Unsupported("unsupported branch target")
        elif expected == "":
            operator = "empty" if positive else "notEmpty"
        else:
            if codes and expected not in codes:
                raise Unsupported(
                    f"branch references unknown choice {expected!r} on {name!r}"
                )
            if target.get("inputType") == "number" and not positive:
                raise Unsupported("numeric inequality on an unanswered field")
            operator = "equals" if positive else "notEquals"
        condition = {"targetId": target["id"], "operator": operator}
        if operator not in {"empty", "notEmpty"}:
            condition["expected"] = expected
        conditions.append(condition)
        rest = rest[match.end() :]
        if rest:
            conjunction = re.match(r"(?i)(AND\b|OR\b|&|\|)\s*", rest)
            if not conjunction:
                raise Unsupported(f"unsupported branch: {expression}")
            operators.add(
                {"&": "AND", "|": "OR"}.get(conjunction[1], conjunction[1].upper())
            )
            rest = rest[conjunction.end() :]
            if not rest or len(operators) > 1:
                raise Unsupported("mixed or incomplete branching expression")
    return {
        "effect": "visible",
        "logic": next(iter(operators), "AND"),
        "conditions": conditions,
    }


def visibility_rules(expression, previous):
    if not expression.startswith("("):
        return [branch_rule(expression, previous)]
    # PhenX diet interviews group quantity and unit conditions, e.g.
    # ([quantity]>1 AND [unit]=1) OR ([quantity]>14 AND [unit]=2).
    # eSheet shows a field if any of its visibility rules matches.
    if not expression.endswith(")"):
        raise Unsupported(f"unsupported grouped branch: {expression}")
    groups = re.split(r"\)\s+OR\s+\(", expression[1:-1], flags=re.I)
    if any(re.search(r"""[()'"]""", group) for group in groups):
        raise Unsupported(f"unsupported nesting or quoted operand in grouped branch: {expression}")
    return [branch_rule(group, previous) for group in groups]


def field_from_row(row, previous, names, edits, protocol_id, variable_ids):
    name, kind, raw_note = row[NAME], row[TYPE], row[NOTE]
    if kind not in NATIVE:
        raise Unsupported(f"field type {kind!r} requires review")
    # Some packages repeat the six-digit *protocol* ID in every field note.
    # Retain that source marker without inventing a variable ID from it.
    protocol_marker = raw_note in {"PX" + protocol_id, "PX" + str(int(protocol_id))}
    published = VARIABLE_ID.findall(raw_note)
    if len(published) > 1 or (
        not protocol_marker and re.search(r"\bPX[0-9]", VARIABLE_ID.sub("", raw_note))
    ):
        raise Unsupported("ambiguous PhenX identifier in field note")
    mapped_id = variable_ids.get(name)
    if mapped_id and published and mapped_id != published[0]:
        raise ValueError(
            "variable ID conflicts with the published mapping in source.json"
        )
    identifier = published[0] if published else mapped_id or name
    field = {"id": identifier, "fieldType": NATIVE[kind]}
    original = row[LABEL]
    question = original
    if name in edits:
        edit = edits.pop(name)
        if (
            not isinstance(edit, dict)
            or edit.get("from") != original
            or not isinstance(edit.get("to"), str)
            or not edit["to"].strip()
        ):
            raise ValueError("reviewed question edit does not match the pinned source")
        question = edit["to"]
    if not question:
        raise Unsupported("empty field label requires review")
    if row[NUMBER]:
        question = row[NUMBER] + " " + question
    display = kind == "descriptive"
    field["content" if display else "question"] = plain_text(
        question, names, display=display
    )
    options = row[CHOICES]
    if kind in {"yesno", "truefalse"}:
        if options:
            raise Unsupported(f"{kind} with custom choices")
        options = "1, Yes | 0, No" if kind == "yesno" else "1, True | 0, False"
    if field["fieldType"] in CHOICE_TYPES:
        field["options"] = choices(options, names)
    elif options:
        raise Unsupported("unexpected choices, calculations or slider labels")
    if row[REQUIRED]:
        if row[REQUIRED].lower() != "y" or display:
            raise Unsupported(f"unsupported required flag {row[REQUIRED]!r}")
        field["required"] = True
    apply_validation(row, field)
    if row[BRANCH]:
        field["rules"] = visibility_rules(row[BRANCH], previous)
    source = {"variableId": identifier} if published or mapped_id else {}
    if mapped_id and not published:
        source["variableIdSource"] = "source.json variableIds"
    source.update(redcapName=name, originalQuestion=original)
    if row["Matrix Group Name"]:
        if kind != "radio":
            raise Unsupported("only unranked radio matrix rows are supported")
        source["matrixGroup"] = row["Matrix Group Name"]
    if re.search(r"<[a-z/!?]", original, re.IGNORECASE):
        source["textAdaptation"] = "Converted neutral REDCap HTML layout to plain text."
    placeholders = [
        o["id"]
        for o in field.get("options", [])
        if re.fullmatch(r"UNDEFINED(?:_CODE)?(?:_[0-9]+)?", o["id"])
    ]
    if placeholders:
        source["sourcePlaceholderCodes"] = placeholders
    if row[BRANCH]:
        source["branchingLogic"] = row[BRANCH]
    note = "" if protocol_marker else VARIABLE_ID.sub("", raw_note).strip()
    if note or protocol_marker:
        source["fieldNote"] = raw_note
    if note:
        note = plain_text(note, names, display=True)
    section = plain_text(row[SECTION], names, display=True)
    if section and row[BRANCH]:
        raise Unsupported("conditional section header requires review")
    field["_sourceData"] = {"phenx": source}
    fields = []
    if section:
        fields.append(
            {
                "id": "heading-" + identifier,
                "fieldType": "display",
                "content": section,
                "_sourceData": {"phenx": {"redcapName": name, "sourceColumn": SECTION}},
            }
        )
    fields.append(field)
    if note:
        fields.append(
            {
                "id": "note-" + identifier,
                "fieldType": "display",
                "content": note,
                **({"rules": field["rules"]} if "rules" in field else {}),
                "_sourceData": {"phenx": {"redcapName": name, "sourceColumn": NOTE}},
            }
        )
    return field, fields


def convert(source, rows):
    admin, *questions = rows
    pid = source["protocolId"]
    if (
        not re.fullmatch(r"(?:[a-z][a-z0-9_-]*_)?record_id", admin[NAME], re.IGNORECASE)
        or admin[TYPE] != "text"
        or admin[LABEL].casefold() != "record id"
        or admin[NOTE] not in {"", "PX" + pid, "PX" + str(int(pid))}
        or any(
            value
            for key, value in admin.items()
            if key not in {NAME, FORM, TYPE, LABEL, NOTE}
        )
    ):
        raise Unsupported(
            "first row is not the expected REDCap administrative record ID"
        )
    if not admin[FORM] or any(r[FORM] != admin[FORM] for r in questions):
        raise Unsupported("multiple instruments in a single CSV")
    names = {r[NAME].lower() for r in rows}
    if len(names) != len(rows) or any(
        not re.fullmatch(FIELD_NAME, n) or n in {"constructor", "prototype"}
        for n in names
    ):
        raise ValueError("invalid or duplicate REDCap field names")
    variable_ids = source.get("variableIds", {})
    if not isinstance(variable_ids, dict) or any(
        key not in {r[NAME] for r in questions}
        or not isinstance(value, str)
        or not VARIABLE_ID.fullmatch(value)
        for key, value in variable_ids.items()
    ):
        raise ValueError(
            "source.json variableIds must map actual REDCap names to published PhenX variable IDs"
        )
    previous, fields, edits = {}, [], dict(source.get("questionEdits", {}))
    for row in questions:
        try:
            field, additions = field_from_row(
                row, previous, names, edits, pid, variable_ids
            )
        except ValueError as exc:
            raise type(exc)(f"{row[NAME]}: {exc}") from exc
        previous[row[NAME].lower()] = field
        fields.extend(additions)
    if edits:
        raise ValueError(
            "unknown fields in reviewed question edits: " + ", ".join(edits)
        )
    if len({f["id"] for f in fields}) != len(fields):
        raise ValueError("duplicate output field IDs")
    if all(f["fieldType"] == "display" for f in fields):
        raise Unsupported("no answer fields in instrument")
    return {
        "id": "phenx-" + pid,
        "title": source["title"],
        "description": source["attribution"],
        "_sourceData": {
            "phenx": source,
            "redcap": {"administrativeRecord": admin[NAME]},
        },
        "pages": [{"id": "survey", "fields": fields}],
    }
