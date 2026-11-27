"""Read the official OOXML with the standard library, independently of openpyxl."""
from __future__ import annotations

from decimal import Decimal, ROUND_HALF_UP
from pathlib import PurePosixPath
import re
import xml.etree.ElementTree as ET
from zipfile import ZipFile


def official_rows(path):
    with ZipFile(path) as book:
        xml = lambda member: ET.fromstring(book.read(member))
        namespaces = {"s": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
        relation_attr = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id"
        sheets = xml("xl/workbook.xml").findall("s:sheets/s:sheet", namespaces)
        sheet_id, = [s.attrib[relation_attr] for s in sheets if s.attrib["name"] == "Occupations"]
        relations = xml("xl/_rels/workbook.xml.rels")
        dest, = [r.attrib["Target"] for r in relations if r.attrib["Id"] == sheet_id]
        sheet = xml(str(PurePosixPath("xl") / dest))
        text = ["".join(t.text or "" for t in item.findall(".//s:t", namespaces))
                for item in xml("xl/sharedStrings.xml")]
        rows = []
        seen = set()
        for row in sheet.findall("s:sheetData/s:row", namespaces):
            cells = {}
            for cell in row.findall("s:c", namespaces):
                val = cell.findtext("s:v", namespaces=namespaces)
                if val is None:
                    continue
                col = re.match(r"[A-Z]+", cell.attrib["r"]).group()
                cells[col] = text[int(val)] if cell.attrib.get("t") == "s" else val
            if cells.get("C", "").strip() != "Line item":
                continue
            occ = cells.get("B", "").strip()
            if not occ or occ in seen or not {"D", "E"} <= cells.keys():
                continue
            try:
                old, new = (Decimal(cells[c]) for c in ("D", "E"))
            except ArithmeticError:
                continue
            if not old.is_finite() or not new.is_finite():
                continue
            seen.add(occ)
            rows.append({"id": occ, "title": cells["A"], "row": int(row.attrib["r"]),
                         "opening": str(old), "current": str(new)})
            if len(rows) == 16:
                break
        if not rows:
            raise ValueError("No eligible official cells")
        return rows


def rounded(value):
    return Decimal(str(value)).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)


def evaluate(path, candidates, checks):
    rows = official_rows(path)
    gold = {edition + "/" + row["id"]: Decimal(row[edition]) for row in rows
            for edition in ("current", "opening")}
    fields = []
    truth_by_candidate = {}
    for name, values in candidates.items():
        if values.keys() != gold.keys():
            raise ValueError("Candidate and publisher field inventories differ")
        wrong = set()
        display_wrong = set()
        for field, target in gold.items():
            actual = values[field]
            error = None if actual is None else Decimal(str(actual)) - target
            if error is None or abs(error) > Decimal("1e-9"):
                wrong.add(field)
            if actual is None or rounded(actual) != rounded(target):
                display_wrong.add(field)
            fields.append({"candidate": name, "field": field, "actual": actual,
                           "publisher": str(target), "signed_error": None if error is None else str(error),
                           "wrong": field in wrong, "display_wrong": field in display_wrong})
        truth_by_candidate[name] = (wrong, display_wrong)
    verdicts = []
    for decision in checks:
        wrong, display_wrong = truth_by_candidate[decision["candidate"]]
        flags = set(decision["flagged"])
        verdicts.append({**decision, "wrong_count": len(wrong), "visible_wrong_count": len(display_wrong),
                         "wrong_current": sum(k.startswith("current/") for k in wrong),
                         "wrong_opening": sum(k.startswith("opening/") for k in wrong),
                         "caught_fields": sorted(wrong & flags), "missed_fields": sorted(wrong - flags),
                         "false_alarms": sorted(flags - wrong),
                         "false_acceptance": decision["accept"] and bool(wrong),
                         "false_rejection": decision["status"] == "reject" and not wrong})
    return {"official_rows": rows, "field_scores": fields, "decisions": verdicts}
