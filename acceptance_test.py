"""Independent acceptance test for the offline SOP release package.

Run with Python 3.11+ from any working directory:
    python /path/to/sop-release-check/acceptance_test.py
"""

import json
import posixpath
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from xml.etree import ElementTree
from zipfile import ZipFile


ROOT = Path(__file__).resolve().parent
HEADERS = ["编号", "分组", "检查项", "核对方法", "责任角色", "不通过处理", "核对方式"]
FIELDS = ("id", "group", "check", "method", "role", "remediation")
GROUPS = (
    ("C", "内容完整性"),
    ("E", "执行可行性"),
    ("D", "数据与系统"),
    ("R", "发布与沟通"),
)
EXPECTED_IDS = tuple(f"{prefix}{n:02}" for prefix, _ in GROUPS for n in range(1, 7))
AUTO_IDS = frozenset(
    ["C01", "C02", "C03", "C04", "C05", "D01", "D02", "D03", "D04", "R01", "R02"]
)
CASES = (
    ("pass.json", 0, None),
    ("fail_duplicate_step_key.json", 1, "D01"),
    ("fail_unpublished_article.json", 1, "C05"),
    ("fail_proposal_status.json", 1, "R02"),
)
SHEETS_NS = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
RELS_NS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
PACKAGE_NS = "http://schemas.openxmlformats.org/package/2006/relationships"


def parse_md_row(line):
    """Decode Markdown table delimiters without stripping content formatting."""
    line = line.strip()
    if not line.startswith("|") or not line.endswith("|"):
        raise ValueError(f"Invalid Markdown table row: {line}")
    cells = [""]
    escape = False
    for char in line[1:-1]:
        if escape:
            cells[-1] += char if char in "\\|" else f"\\{char}"
            escape = False
        elif char == "\\":
            escape = True
        elif char == "|":
            cells.append("")
        else:
            cells[-1] += char
    if escape:
        raise ValueError(f"Incomplete Markdown escape: {line}")
    return [cell.strip() for cell in cells]


def markdown_table(path):
    lines = path.read_text(encoding="utf-8").splitlines()
    headers = [
        index
        for index, line in enumerate(lines)
        if line.strip().startswith("|") and parse_md_row(line) == HEADERS
    ]
    if len(headers) != 1:
        raise ValueError(f"Expected one seven-column Markdown checklist, found {len(headers)}")
    start = headers[0]
    separator = parse_md_row(lines[start + 1])
    if len(separator) != len(HEADERS) or not all(
        re.fullmatch(r":?-{3,}:?", cell) for cell in separator
    ):
        raise ValueError("Markdown checklist table has no valid separator")
    rows = []
    for line in lines[start + 2 :]:
        if not line.strip().startswith("|"):
            break
        rows.append(parse_md_row(line))
    return rows


def qualified_excel(tag):
    return f"{{{SHEETS_NS}}}{tag}"


def rich_text(node):
    """Read visible text in plain or rich shared strings, excluding phonetics."""
    if node is None:
        return ""
    parts = [node.findtext(qualified_excel("t"), default="")]
    parts.extend(
        run.findtext(qualified_excel("t"), default="")
        for run in node.findall(qualified_excel("r"))
    )
    return "".join(parts)


def excel_cell(cell, shared_strings):
    raw = cell.findtext(qualified_excel("v"), default="")
    cell_type = cell.attrib.get("t")
    if cell_type == "inlineStr":
        return rich_text(cell.find(qualified_excel("is")))
    if cell_type == "s":
        return shared_strings[int(raw)]
    return raw


def excel_rows(path):
    with ZipFile(path) as workbook:
        invalid = workbook.testzip()
        if invalid:
            raise ValueError(f"Workbook entry has an invalid checksum: {invalid}")
        book = ElementTree.fromstring(workbook.read("xl/workbook.xml"))
        sheets = [
            node
            for node in book.iter(qualified_excel("sheet"))
            if node.attrib.get("name") == "上线前检查表"
        ]
        if len(sheets) != 1:
            raise ValueError("Workbook must contain one 上线前检查表 sheet")
        relation_id = sheets[0].attrib[f"{{{RELS_NS}}}id"]
        relations = ElementTree.fromstring(workbook.read("xl/_rels/workbook.xml.rels"))
        targets = [
            rel.attrib["Target"]
            for rel in relations.findall(f"{{{PACKAGE_NS}}}Relationship")
            if rel.attrib.get("Id") == relation_id
        ]
        if len(targets) != 1:
            raise ValueError("Checklist worksheet relationship is missing or ambiguous")
        target = targets[0]
        worksheet_path = (
            target.lstrip("/")
            if target.startswith("/")
            else posixpath.normpath(posixpath.join("xl", target))
        )
        worksheet = ElementTree.fromstring(workbook.read(worksheet_path))
        strings = []
        if "xl/sharedStrings.xml" in workbook.namelist():
            shared = ElementTree.fromstring(workbook.read("xl/sharedStrings.xml"))
            strings = [rich_text(node) for node in shared.findall(qualified_excel("si"))]
        rows = []
        for row in worksheet.iter(qualified_excel("row")):
            data = {}
            for cell in row.findall(qualified_excel("c")):
                address = cell.attrib["r"]
                column = re.fullmatch(r"([A-Z]+)[1-9][0-9]*", address)
                if column is None:
                    raise ValueError(f"Invalid worksheet cell address: {address}")
                data[column.group(1)] = excel_cell(cell, strings)
            rows.append(data)
    return rows


def workbook_table(path):
    columns = "BCDEFGH"
    cells = [[row.get(column, "") for column in columns] for row in excel_rows(path)]
    headers = [index for index, row in enumerate(cells) if row == HEADERS]
    if len(headers) != 1:
        raise ValueError(f"Expected one Excel checklist header in columns B–H, found {len(headers)}")
    return [row for row in cells[headers[0] + 1 :] if any(row)]


def run_cli(*args, input_text=None):
    command = [sys.executable, "-B", str(ROOT / "check_sop_release.py"), *map(str, args)]
    return subprocess.run(
        command,
        cwd=ROOT.parent,
        input=input_text,
        capture_output=True,
        encoding="utf-8",
        check=False,
        timeout=20,
    )


def run_with_input(text):
    if Path("/dev/stdin").exists():
        return run_cli("/dev/stdin", input_text=text)
    with tempfile.TemporaryDirectory(prefix="sop-release-acceptance-") as folder:
        path = Path(folder) / "input.json"
        path.write_text(text, encoding="utf-8")
        return run_cli(path)


def load_passing_fixture():
    path = ROOT / "fixtures" / "pass.json"
    return json.loads(path.read_text(encoding="utf-8"))


class AcceptanceTest(unittest.TestCase):
    def test_checklist_contents_agree(self):
        canonical = json.loads((ROOT / "checklist.json").read_text(encoding="utf-8"))
        self.assertEqual(canonical["schema_version"], 1)
        items = canonical["items"]
        self.assertEqual(tuple(item["id"] for item in items), EXPECTED_IDS)
        names = dict(GROUPS)
        expected = []
        for item in items:
            with self.subTest(check=item["id"]):
                self.assertEqual(item["group"], names[item["id"][0]])
                for field in FIELDS:
                    self.assertIsInstance(item[field], str, f"field {field}")
                    self.assertTrue(item[field].strip(), f"empty field {field}")
                automatic = item["id"] in AUTO_IDS
                self.assertEqual(item["mode"], "auto" if automatic else "manual")
                expected.append([item[field] for field in FIELDS] + ["自动" if automatic else "人工"])

        md_rows = markdown_table(ROOT / "checklist.md")
        xlsx_rows = workbook_table(ROOT / "checklist.xlsx")
        self.assertEqual(len(md_rows), 24)
        self.assertEqual(len(xlsx_rows), 24)
        for check_id, md, xlsx, reference in zip(EXPECTED_IDS, md_rows, xlsx_rows, expected, strict=True):
            with self.subTest(check=check_id):
                self.assertEqual(md, reference, "Markdown cells differ from the approved checklist")
                self.assertEqual(xlsx, md, "Excel cells differ from the Markdown checklist")

    def test_all_four_fixtures(self):
        for file_name, exit_code, expected_failure in CASES:
            with self.subTest(fixture=file_name):
                fixture = ROOT / "fixtures" / file_name
                result = run_cli(fixture)
                self.assertEqual(result.returncode, exit_code, result.stderr or result.stdout)
                report = json.loads(result.stdout)
                items = report["items"]
                self.assertEqual(tuple(item["id"] for item in items), EXPECTED_IDS)
                expected_statuses = {
                    check_id: (
                        "fail"
                        if check_id == expected_failure
                        else "pass"
                        if check_id in AUTO_IDS
                        else "manual"
                    )
                    for check_id in EXPECTED_IDS
                }
                self.assertEqual({item["id"]: item["status"] for item in items}, expected_statuses)
                for item in items:
                    self.assertIsInstance(item["reason"], str)
                    self.assertTrue(item["reason"].strip(), f"missing reason for {item['id']}")
                self.assertEqual(
                    {key: report["summary"][key] for key in ("pass", "fail", "manual")},
                    {"pass": 11 - exit_code, "fail": exit_code, "manual": 13},
                )
                if expected_failure is None:
                    repeated = run_cli(fixture)
                    self.assertEqual(repeated.returncode, 0, repeated.stderr)
                    same_report = json.loads(repeated.stdout)
                    self.assertEqual(same_report["items"], items)
                    self.assertEqual(same_report["summary"], report["summary"])

    def test_input_errors_and_missing_argument(self):
        self.assertEqual(run_cli().returncode, 2)
        unsupported_schema = load_passing_fixture()
        unsupported_schema["schema_version"] = "unknown"
        missing_steps = load_passing_fixture()
        del missing_steps["steps"]
        cases = (
            ("malformed JSON", "{"),
            ("non-object root", "[]"),
            ("empty object", "{}"),
            ("unsupported schema version", json.dumps(unsupported_schema)),
            ("missing steps", json.dumps(missing_steps)),
        )
        for name, data in cases:
            with self.subTest(case=name):
                result = run_with_input(data)
                self.assertEqual(result.returncode, 2, result.stderr or result.stdout)

    def test_each_remaining_automatic_check_rejects_a_counterexample(self):
        cases = {
            "C01": [(("steps", 0, "owner_role"), "")],
            "C02": [(("steps", 0, "completion_criteria"), " ")],
            "C03": [
                (("steps", 0, "materials"), ["虚构材料"]),
                (("steps", 0, "no_materials"), True),
            ],
            "C04": [(("steps", 0, "kb_article_ids"), ["KB-DEMO-NOT-FOUND"])],
            "D02": [(("form_fields", 0, "type"), "invalid-demo-type")],
            "D03": [(("form_fields", 0, "required"), "false")],
            "D04": [(("reporting_dependencies",), ["field_not_present"])],
            "R01": [(("change_log",), "")],
        }
        for check_id, changes in cases.items():
            with self.subTest(check=check_id):
                data = load_passing_fixture()
                for fields, value in changes:
                    target = data
                    for field in fields[:-1]:
                        target = target[field]
                    target[fields[-1]] = value
                result = run_with_input(json.dumps(data))
                self.assertEqual(result.returncode, 1, result.stderr or result.stdout)
                report = json.loads(result.stdout)
                failures = [item["id"] for item in report["items"] if item["status"] == "fail"]
                self.assertEqual(failures, [check_id])


if __name__ == "__main__":
    unittest.main(verbosity=2)
