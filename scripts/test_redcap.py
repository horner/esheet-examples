"""Offline conversion tests using synthetic, non-clinical rows and packages."""

import csv
import io
import unittest
from sys import float_info
from zipfile import ZipFile

import phenx_dd
from redcap import (
    BRANCH,
    CHOICES,
    FORM,
    HEADERS,
    LABEL,
    MAXIMUM,
    MINIMUM,
    NAME,
    NOTE,
    REQUIRED,
    SECTION,
    TYPE,
    VALIDATION,
    Unsupported,
    convert,
    read_rows,
)


def row(name, kind, title, *, note="", **extra):
    return dict.fromkeys(HEADERS, "") | {
        NAME: name,
        TYPE: kind,
        LABEL: title,
        FORM: "synthetic_form",
        NOTE: note,
        **extra,
    }


def fixture(*questions):
    return [row("example_record_id", "text", "Record ID", note="PX81001"), *questions]


def form(rows, **overrides):
    source = {
        "protocolId": "081001",
        "title": "Example",
        "attribution": "Example credit",
    }
    return convert(source | overrides, rows)


def archive(rows, extras=()):
    out = io.StringIO(newline="")
    writer = csv.DictWriter(out, fieldnames=sorted(HEADERS))
    writer.writeheader()
    writer.writerows(rows)
    stream = io.BytesIO()
    with ZipFile(stream, "w") as package:
        package.writestr("instrument.csv", out.getvalue())
        package.writestr("OriginID.txt", "redcap.phenxtoolkit.org")
        for extra in extras:
            package.writestr(extra, b"content")
    return stream.getvalue()


class RedcapTest(unittest.TestCase):
    def test_ids_options_instructions_and_source_constraints(self):
        source = fixture(
            row(
                "Check-Items",
                "checkbox",
                "Choose items",
                note="PX81001",
                **{
                    CHOICES: "08, Eighth | UNDEFINED_CODE, No specific code",
                    SECTION: "Instructions",
                },
            ),
            row(
                "Quantity",
                "text",
                "How many?",
                note="Enter a quantity.",
                **{
                    REQUIRED: "y",
                    VALIDATION: "number",
                    MINIMUM: "0",
                    MAXIMUM: "9",
                    BRANCH: "[check-items(08)] = '1'",
                },
            ),
            row("show_message", "descriptive", "Thanks for taking part."),
        )
        result = form(
            read_rows(archive(source)), variableIds={"Check-Items": "PX081001010000"}
        )
        header, first, qty, footnote, end = result["pages"][0]["fields"]
        self.assertEqual(header["content"], "Instructions")
        self.assertEqual(first["id"], "PX081001010000")
        self.assertEqual(first["fieldType"], "check")
        self.assertEqual(first["options"][0]["id"], "08")
        self.assertEqual(
            first["_sourceData"]["phenx"]["sourcePlaceholderCodes"], ["UNDEFINED_CODE"]
        )
        self.assertEqual(qty["id"], "Quantity")
        self.assertNotIn("variableId", qty["_sourceData"]["phenx"])
        self.assertTrue(qty["required"])
        self.assertEqual(
            qty["validators"],
            [{"type": "number"}, {"type": "numberBetween", "params": [0, 9]}],
        )
        self.assertEqual(
            qty["rules"][0]["conditions"],
            [{"targetId": first["id"], "operator": "includes", "expected": "08"}],
        )
        self.assertEqual(footnote["content"], "Enter a quantity.")
        self.assertEqual(footnote["rules"], qty["rules"])
        self.assertEqual(end["fieldType"], "display")

    def test_one_sided_numeric_limits_include_the_declared_endpoint(self):
        for lower, upper, bounds in [
            ("0", "", [0, float_info.max]),
            ("", "-2", [-float_info.max, -2]),
        ]:
            with self.subTest(lower=lower, upper=upper):
                question = row(
                    "quantity",
                    "text",
                    "Quantity",
                    **{
                        VALIDATION: "number",
                        MINIMUM: lower,
                        MAXIMUM: upper,
                    },
                )
                field = form(fixture(question))["pages"][0]["fields"][0]
                limit = field["validators"][1]
                self.assertEqual(limit["type"], "numberBetween")
                self.assertEqual(limit["params"], bounds)
                self.assertIn(lower or upper, limit["message"])

    def test_flat_branch_terms_are_remapped_to_original_codes(self):
        rows = fixture(
            row(
                "source_choice",
                "radio",
                "Select",
                note="PX081001010000",
                **{CHOICES: "2, One | 4, Two"},
            ),
            row(
                "extra",
                "notes",
                "Details",
                **{BRANCH: "[source_choice]=2 OR [SOURCE_CHOICE]='4'"},
            ),
        )
        self.assertEqual(
            form(rows)["pages"][0]["fields"][1]["rules"],
            [
                {
                    "effect": "visible",
                    "logic": "OR",
                    "conditions": [
                        {
                            "targetId": "PX081001010000",
                            "operator": "equals",
                            "expected": "2",
                        },
                        {
                            "targetId": "PX081001010000",
                            "operator": "equals",
                            "expected": "4",
                        },
                    ],
                }
            ],
        )
        conflicting = {"source_choice": "PX081001990000"}
        with self.assertRaisesRegex(ValueError, "conflicts"):
            form(rows, variableIds=conflicting)

    def test_unsupported_content_cannot_silently_disappear(self):
        for field, reason in [
            (row("total", "calc", "Total", **{CHOICES: "sum([other])"}), "field type"),
            (
                row(
                    "ambiguous",
                    "text",
                    "Some answer",
                    **{CHOICES: "1, First | 2, Second"},
                ),
                "unexpected choices",
            ),
            (row("count", "text", "Count", **{VALIDATION: "integer"}), "validation"),
            (
                row("followup", "notes", "More", **{BRANCH: "[missing]='2'"}),
                "references unknown",
            ),
            (
                row("instruct", "descriptive", "See <img src='resource.png'>"),
                "embedded content",
            ),
        ]:
            with (
                self.subTest(reason=reason),
                self.assertRaisesRegex(Unsupported, reason),
            ):
                form(fixture(field))
        with self.assertRaisesRegex(Unsupported, "additional ZIP content"):
            read_rows(
                archive(
                    fixture(row("one", "notes", "Type here")), extras=["picture.png"]
                )
            )

    def test_unranked_matrix_keeps_group_and_visible_instruction_paragraphs(self):
        instructions = (
            '<div class="rich-text-field-label"><p>Step one</p><p>Step two</p></div>'
        )
        rows = fixture(
            row("help", "descriptive", instructions),
            row(
                "question",
                "radio",
                "Rating",
                **{CHOICES: "0, No | 1, Yes", "Matrix Group Name": "ratings"},
            ),
        )
        field, radio = form(read_rows(archive(rows)))["pages"][0]["fields"]
        self.assertEqual(field["content"], "Step one\nStep two")
        self.assertEqual(
            field["_sourceData"]["phenx"]["originalQuestion"], instructions
        )
        self.assertEqual(radio["_sourceData"]["phenx"]["matrixGroup"], "ratings")
        rows[-1]["Matrix Ranking?"] = "y"
        with self.assertRaisesRegex(Unsupported, "Matrix Ranking"):
            read_rows(archive(rows))

    def test_admin_collisions_and_reviewed_edits(self):
        unreviewed = fixture(row("record_id", "text", "Participant identifier"))
        unreviewed[0][LABEL] = "A real question; do not drop it"
        with self.assertRaisesRegex(Unsupported, "administrative"):
            form(unreviewed)
        rows = fixture(row("upper", "radio", "Choose", **{CHOICES: "0, No | 0, Yes"}))
        with self.assertRaisesRegex(Unsupported, "duplicate choice"):
            form(rows)
        rows = fixture(row("example", "notes", "Original wording"))
        with self.assertRaisesRegex(ValueError, "does not match"):
            form(
                rows,
                questionEdits={"example": {"from": "Changed upstream", "to": "New"}},
            )


class DataDictionaryTest(unittest.TestCase):
    def setUp(self):
        self.ids = ["PX999999010000", "PX999999020000"]
        self.review = dict(zip(self.ids, ["radio", "check"]))
        self.source = {
            "title": "Synthetic example",
            "protocolId": "999999",
            "attribution": "Example",
            "url": "https://example.org",
            "dataDictionary": {"fieldTypes": self.review},
        }

    def csv(
        self,
        *,
        condition="ASK IF Q1 = 01",
        second_type="encoded values",
        second_id=None,
    ):
        text = io.StringIO(newline="")
        writer = csv.writer(text)
        writer.writerow([*phenx_dd.COLUMNS, "VALUES", ""])
        for index, (variable, prompt, comment, field_type, options) in enumerate(
            (
                (
                    self.ids[0],
                    "Start?",
                    "",
                    "encoded values",
                    ["01 = Yes", "02 = No (skip to end)"],
                ),
                (
                    second_id or self.ids[1],
                    "Choose all",
                    condition,
                    second_type,
                    ["A = Alpha", "B = Beta"],
                ),
            )
        ):
            row = {
                "VARNAME": f"example_{index}",
                "VARDESC": prompt,
                "DOCFILE": "DCW_999999.doc",
                "TYPE": field_type,
                "COMMENT1": comment,
                "VARIABLE_SOURCE": "PhenX",
                "SOURCE_VARIABLE_ID": variable,
            }
            writer.writerow([*(row.get(k, "") for k in phenx_dd.COLUMNS), *options])
        return text.getvalue().encode()

    def test_reviewed_response_type_ids_and_skip(self):
        first, second = phenx_dd.convert(self.source, self.csv())["pages"][0]["fields"]
        self.assertEqual([o["id"] for o in first["options"]], ["01", "02"])
        self.assertEqual(second["fieldType"], "check")
        self.assertEqual(
            second["rules"][0]["conditions"],
            [{"targetId": self.ids[0], "operator": "equals", "expected": "01"}],
        )
        self.assertEqual(second["_sourceData"]["phenx"]["dictionaryName"], "example_1")
        self.assertNotIn("redcapName", second["_sourceData"]["phenx"])

    def test_incomplete_or_conflicting_dictionary_is_withheld(self):
        for kwargs in (
            {"condition": "ASK IF Q1 = 02"},
            {"condition": ""},
            {"condition": "ASK IF Q2 = B"},
            {"condition": "ASK IF Q1 = 99"},
            {"second_type": "integer"},
            {"second_id": self.ids[0]},
        ):
            with self.subTest(kwargs=kwargs), self.assertRaises(ValueError):
                phenx_dd.convert(self.source, self.csv(**kwargs))
        self.review.pop(self.ids[1])
        with self.assertRaisesRegex(Unsupported, "must be reviewed"):
            phenx_dd.convert(self.source, self.csv())


if __name__ == "__main__":
    unittest.main()
