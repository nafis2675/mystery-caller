"""The Excel workbook: tests, results with reasons, transcripts and a summary."""
import io

from openpyxl import Workbook, load_workbook
from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
from openpyxl.formatting.rule import CellIsRule
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.datavalidation import DataValidation

VERSIONS = {"normal": "Normal", "mistake": "Planted mistake"}
TEST_COLUMNS = [("ID", 7, "id"), ("Title", 30, "title"), ("Kind", 20, "kind"), ("Caller", 34, "caller"),
                ("What the caller wants", 48, "goal"), ("First sentence", 38, "opening"),
                ("Pass conditions (one per line)", 60, "checks"), ("Approved by a person", 13, "approved"),
                ("Written by", 11, "source"), ("Reference key", 25, "reference_id"), ("Played on day", 13, "day")]
FILLS = {"PASS": "CFEBDD", "FAIL": "F6CFCB", "REVIEW": "FBE7B8", "ERROR": "DDE1E4"}


def add_sheet(book, title, columns, rows):
    sheet = book.create_sheet(title)
    sheet.append([name for name, _ in columns])
    for row in rows:
        sheet.append([None] * len(columns))
        for column, value in enumerate(row, 1):
            cell = sheet.cell(sheet.max_row, column)
            cell.value = ILLEGAL_CHARACTERS_RE.sub("", value) if isinstance(value, str) and not isinstance(value, Formula) else value
            if isinstance(value, str) and not isinstance(value, Formula):
                cell.data_type = "s"  # text from a model must never run as a formula
            cell.alignment = Alignment(wrap_text=True, vertical="top")
    for number, (_, width) in enumerate(columns, 1):
        sheet.column_dimensions[get_column_letter(number)].width = width
        head = sheet.cell(1, number)
        head.font = Font(bold=True, color="FFFFFF")
        head.fill = PatternFill("solid", fgColor="17403A")
        head.alignment = Alignment(wrap_text=True, vertical="center")
    sheet.freeze_panes = "A2"
    if rows:
        sheet.auto_filter.ref = sheet.dimensions
    return sheet


class Formula(str):
    """Marks a formula that this file wrote itself."""


def build(agent, tests, runs):
    book = Workbook()
    summary = book.active
    summary.title = "Summary"
    done = [r for r in runs if r["verdict"]]

    test_rows = [["\n".join(t["checks"]) if key == "checks" else
                  ("yes" if t["approved"] else "no") if key == "approved" else t.get(key, "")
                  for _, _, key in TEST_COLUMNS] for t in tests]
    sheet = add_sheet(book, "Tests", [(n, w) for n, w, _ in TEST_COLUMNS], test_rows)
    choice(sheet, "H", len(tests), '"yes,no"')

    columns = [("Call", 15), ("Time", 18), ("Test", 7), ("Title", 28), ("AI version", 15), ("AI verdict", 11),
               ("Reason", 60), ("Your verdict", 12), ("Same?", 9), ("Your note", 34),
               ("AI tested", 26), ("Grader", 22), ("How serious", 13), ("Slips the caller corrected", 14)]
    rows = []
    for number, run in enumerate(done, 2):
        rows.append([run["id"], run["started"][:16].replace("T", " "), run["test_id"], run["test"]["title"],
                     VERSIONS[run["version"]], run["verdict"], reason(run), run["person"],
                     Formula(f'=IF(OR(H{number}="",F{number}="ERROR"),"",IF(H{number}=F{number},"yes","no"))'),
                     run["person_note"], run["models"]["agent"], run["models"]["judge"], run.get("level") or "",
                     sum(len(c.get("evidence_turns", [])) for c in run["checks"] if c["result"] == "slip")])
    sheet = add_sheet(book, "Results", columns, rows)
    choice(sheet, "H", len(rows), '"PASS,FAIL"')
    color(sheet, f"F2:F{len(rows) + 1}")
    color(sheet, f"H2:H{len(rows) + 1}")

    rows = [[r["id"], r["test_id"], VERSIONS[r["version"]], n, c["check"], c["result"].upper()
             if c["result"] != "unclear" else "REVIEW", c["reason"], c["quote"], "yes" if c["quote_found"] else "no"]
            for r in done for n, c in enumerate(r["checks"], 1)]
    sheet = add_sheet(book, "Checks", [("Call", 15), ("Test", 7), ("AI version", 15), ("No.", 6),
                                       ("Pass condition", 50), ("Result", 11), ("Reason", 55),
                                       ("Words from the call", 45), ("Words found in call", 12)], rows)
    color(sheet, f"F2:F{len(rows) + 1}")

    rows = [[r["id"], r["test_id"], VERSIONS[r["version"]], n, "AI" if t["who"] == "agent" else "Caller", t["text"]]
            for r in done for n, t in enumerate(r["turns"], 1)]
    add_sheet(book, "Transcripts", [("Call", 15), ("Test", 7), ("AI version", 15), ("Turn", 6),
                                    ("Speaker", 10), ("Words", 90)], rows)

    fill_summary(summary, agent, tests, len(done) + 1)
    out = io.BytesIO()
    book.save(out)
    return out.getvalue()


def fill_summary(sheet, agent, tests, last):
    sheet["A1"] = f"Mystery Caller: {agent['name']}"
    sheet["A1"].data_type = "s"
    sheet["A1"].font = Font(bold=True, size=14)
    sheet["A2"] = "Every call here is between two AIs. The business and the callers are made up unless you added your own."
    sheet["A4"] = "Tests"
    sheet["B4"] = len(tests)
    sheet["A5"] = "Approved by a person"
    sheet["B5"] = sum(t["approved"] for t in tests)
    sheet.append([])
    sheet.append(["All calls", "PASS", "FAIL", "REVIEW", "ERROR"])
    for cell in sheet[sheet.max_row]:
        cell.font = Font(bold=True)
    last = max(last, 2)
    for label in VERSIONS.values():
        row = sheet.max_row + 1
        sheet.cell(row, 1, label)
        for column, verdict in enumerate(("PASS", "FAIL", "REVIEW", "ERROR"), 2):
            sheet.cell(row, column,
                       f'=COUNTIFS(Results!$E$2:$E${last},"{label}",Results!$F$2:$F${last},"{verdict}")')
    row = sheet.max_row + 2
    sheet.cell(row, 1, "Calls you judged yourself")
    sheet.cell(row, 2, f'=COUNTIF(Results!$I$2:$I${last},"yes")+COUNTIF(Results!$I$2:$I${last},"no")')
    sheet.cell(row + 1, 1, "Where you and the AI grader agree")
    sheet.cell(row + 1, 2, f'=COUNTIF(Results!$I$2:$I${last},"yes")')
    sheet.column_dimensions["A"].width = 36
    for letter in "BCDE":
        sheet.column_dimensions[letter].width = 11


def reason(run):
    if run["error"]:
        return run["error"]
    rows = [c for c in run["checks"] if c["result"] != "pass"] or run["checks"]
    return "\n".join(f"{c['check']} → {c['reason']}" for c in rows)


def choice(sheet, column, count, options):
    if count:
        rule = DataValidation(type="list", formula1=options, allow_blank=True)
        sheet.add_data_validation(rule)
        rule.add(f"{column}2:{column}{count + 1}")


def color(sheet, area):
    if sheet.max_row < 2:
        return
    for value, fill in FILLS.items():
        sheet.conditional_formatting.add(area, CellIsRule(
            operator="equal", formula=[f'"{value}"'], fill=PatternFill("solid", bgColor=fill)))


def read_tests(data):
    sheet = load_workbook(io.BytesIO(data), read_only=True, data_only=True)["Tests"]
    rows = sheet.iter_rows(values_only=True)
    head = [str(h or "") for h in next(rows)]
    places = {key: head.index(name) for name, _, key in TEST_COLUMNS if name in head}
    out = []
    for row in rows:
        item = {key: row[place] if place < len(row) else None for key, place in places.items()}
        item["approved"] = str(item.get("approved") or "").strip().lower() == "yes"
        out.append(item)
    return out
