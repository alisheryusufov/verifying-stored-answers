"""Project only publisher headings, identifiers and period labels into the v4 layout."""

from collections import Counter
import hashlib
from pathlib import Path
import re

import openpyxl


class SchemaError(ValueError):
    """The workbook does not establish one unambiguous registered service."""


# Each tuple is (exports, imports, balance); these are the six registered ONS balances.
SERIES = {
    ("L87M", "L87O", "L87K"): "Trade in Goods: Non-EU",
    ("L87S", "L87U", "L87Q"): "Trade in Goods: EU",
    ("L855", "L869", "L86N"): "Trade in Services: Non-EU",
    ("L854", "L868", "L86M"): "Trade in Services: EU",
    ("L84Z", "L865", "L86J"): "Total Trade: Non-EU",
    ("L84Y", "L864", "L86I"): "Total Trade: EU",
}


def normalized(value):
    return " ".join(str(value).replace("\u2011", "-").replace("\u2013", "-").split()).casefold()


def series_headers(sheet, labels, start):
    if not (normalized(labels[start]) == "time period and dataset code row"
            and normalized(labels[start + 1]) == "dataset identifier"):
        raise SchemaError(f"Cannot identify component and series header rows in {sheet.title}")
    captions, identities = sheet.iter_rows(min_row=start+1, max_row=start+2, values_only=True)
    identifiers = [str(v).strip().upper() for v in identities]
    series = []
    for triplet, label in SERIES.items():
        if triplet[2] not in identifiers:
            continue
        if any(identifiers.count(code) != 1 for code in triplet):
            raise SchemaError(f"Ambiguous or missing operands for {triplet[2]} in {sheet.title}")
        columns = [identifiers.index(code) + 1 for code in triplet]
        for pos, role in zip(columns, ("Exports", "Imports", "Balance"), strict=True):
            if normalized(captions[pos-1]) != normalized(f"{label}: {role}"):
                raise SchemaError(f"Changed or ambiguous meaning of {triplet[2]} in {sheet.title}")
        series.append({"label": label, "cdids": list(triplet), "columns": columns})
    return series


def sheet_layout(sheet):
    # Apart from the two marked heading rows in each section, read column A only.
    labels = [v for v, in sheet.iter_rows(min_col=1, max_col=1, values_only=True)]
    headings = [normalized(v) for v in labels]
    markers = {}
    for marker in ("Annual", "Quarterly"):
        if headings.count(marker.casefold()) != 1:
            raise SchemaError(f"Missing or duplicate {marker} header in {sheet.title}")
        markers[marker] = headings.index(marker.casefold()) + 1
    annual, quarterly = markers.values()
    if annual + 2 >= quarterly or quarterly + 2 > len(labels):
        raise SchemaError(f"Invalid annual or quarterly section boundaries in {sheet.title}")
    series = series_headers(sheet, labels, annual)
    if series != series_headers(sheet, labels, quarterly):
        raise SchemaError(f"Annual and quarterly series columns differ in {sheet.title}")
    if not series:
        return None
    if ("current" not in headings[0] or "price" not in headings[0]
            or not any(re.fullmatch(r"figures are in (?:\u00a3|gbp|pounds sterling)\s*million\.?", s)
                       for s in headings[:annual-1])):
        raise SchemaError(f"Current prices or GBP-million units unconfirmed in {sheet.title}")
    periods, counts = {}, Counter()
    for rowno, value in enumerate(labels, start=1):
        if annual + 2 < rowno < quarterly and type(value) is int and 1000 <= value <= 9999:
            field = f"{value}-annual"
        elif rowno > quarterly + 2 and isinstance(value, str) and re.fullmatch(r"\d{4} Q[1-4]", value):
            field = value.replace(" ", "-")
        else:
            continue
        counts[field] += 1
        periods[field] = rowno
    return {"basis": "CP", "title": str(labels[0]), "series": series, "headers": markers,
            "period_rows": {field: row for field, row in periods.items() if counts[field] == 1},
            "duplicate_period_rows": {field: n for field, n in counts.items() if n > 1}}


def workbook_layout(path, record):
    payload = path.read_bytes()
    if len(payload) != record["bytes"] or hashlib.sha256(payload).hexdigest() != record["sha256"]:
        raise ValueError(f"Publisher file identity differs: {path.name}")
    book = openpyxl.load_workbook(path, read_only=True)
    try:
        cover = next((s for s in book if normalized(s.title) == "cover sheet"), None)
        if cover is None or not any("current price" in normalized(v) and "seasonally adjusted" in normalized(v)
                                   for v, in cover.iter_rows(max_col=1, values_only=True)):
            raise SchemaError(f"Seasonally adjusted current prices unconfirmed in {path.name}")
        sheets = {}
        for sheet in book:
            if normalized(sheet.title).endswith(" cp"):
                info = sheet_layout(sheet)
                if info:
                    sheets[sheet.title] = info
        selected = [tuple(g["cdids"]) for info in sheets.values() for g in info["series"]]
        if len(selected) != len(SERIES) or set(selected) != set(SERIES):
            raise SchemaError(f"Six distinct registered balance series were not found in {path.name}")
        notes = next((s for s in book if normalized(s.title) == "notes"), None)
        base_year = None if notes is None else next((str(v) for v, in notes.iter_rows(max_col=1, values_only=True)
                                                    if "as the base year" in normalized(v)), None)
        return {**record, "sheets": sheets, "cvm_base_year_note": base_year}
    finally:
        book.close()


def make_layout(raw_dir, editions, pick):
    """Choose up to five consecutive common complete years using publisher labels alone."""
    books, names, common = {}, {}, None
    for role in ("old", "new"):
        record = editions[str(pick[role])]
        path = Path(raw_dir) / Path(record["path"]).name
        names[role] = path.stem
        info = books[path.stem] = workbook_layout(path, record)
        for sheet in info["sheets"].values():
            fields = set(sheet["period_rows"])
            common = fields if common is None else common & fields
    years = {int(p[:4]) for p in common if p.endswith("-annual")
             and all(f"{p[:4]}-Q{q}" in common for q in range(1, 5))}
    if not years:
        raise SchemaError("No complete, uniquely labelled common calendar year")
    first = last = max(years)
    while last-first < 4 and first-1 in years:
        first -= 1
    for book in books.values():
        for sheet in book["sheets"].values():
            sheet["period_rows"] = {p: r for p, r in sheet["period_rows"].items() if first <= int(p[:4]) <= last}
    return {"notices": {pick["release"]: {"date": pick["release"], **names, "windows": {"CP": [first, last]}}},
            "workbooks": books}
