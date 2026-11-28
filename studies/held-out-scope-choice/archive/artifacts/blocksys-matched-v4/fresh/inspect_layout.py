"""Freeze lookup locations from workbook metadata without reading economic observations."""
import argparse
import hashlib
import json
from pathlib import Path
import re

import openpyxl

HERE = Path(__file__).resolve().parent
NOTICES = {
    "ons-2024-breakdown": {"date": "2024-10-01", "old": "breakdown-v5", "new": "breakdown-v7",
                           "intermediate": "breakdown-v6", "windows": {"CP": [2020, 2022], "CVM": [1997, 2022]}},
    "ons-2025-breakdown": {"date": "2025-07-08", "old": "breakdown-v10", "new": "breakdown-v11",
                           "windows": {"CP": [1997, 2019]}},
}


def cleaned(value):
    return " ".join(str(value).split()).strip()


def tabs(book):
    notes = [cleaned(row[0]) for row in book["Notes"].iter_rows(min_col=1, max_col=1, values_only=True)]
    bases = [n for n in notes if "as the base year" in n]
    if len(bases) != 1:
        raise ValueError("Unrecognized CVM base year note")
    sheets = {}
    for sheet in book.worksheets[2:]:
        basis = sheet.title.split()[-1]
        first = list(sheet.iter_rows(min_row=1, max_row=4, max_col=1, values_only=True))
        if basis not in {"CP", "CVM"} or cleaned(first[3][0]) != "Figures are in £ million":
            raise ValueError(f"Unrecognized unit or price basis in {sheet.title}")
        labels = [r[0] for r in sheet.iter_rows(min_col=1, max_col=1, values_only=True)]
        markers = {part: labels.index(part)+1 for part in ("Annual", "Quarterly")}
        series = {}
        for part, header in markers.items():
            captions, codes = list(sheet.iter_rows(min_row=header+1, max_row=header+2, values_only=True))
            if cleaned(captions[0]) != "Time period and dataset code row" or cleaned(codes[0]) != "Dataset identifier":
                raise ValueError(f"Unrecognized table heading in {sheet.title}")
            local = []
            for pos in range(1, len(captions), 3):
                names = [cleaned(x).rsplit(":", 1) for x in captions[pos:pos+3]]
                if [n[-1].strip().lower() for n in names] != ["exports", "imports", "balance"]:
                    raise ValueError(f"Unrecognized export/import/balance triplet in {sheet.title}: {names}")
                if len({n[0].strip().casefold() for n in names}) != 1:
                    raise ValueError(f"Different series components in {sheet.title}: {names}")
                cdids = [cleaned(c) for c in codes[pos:pos+3]]
                if not all(re.fullmatch("[A-Z0-9]{4}", code) for code in cdids):
                    raise ValueError(f"Unrecognized series identity in {sheet.title}: {cdids}")
                local.append({"label": names[0][0].strip(), "cdids": cdids, "columns": [pos+1,pos+2,pos+3]})
            series[part] = local
        if series["Annual"] != series["Quarterly"]:
            raise ValueError(f"Quarter and year column definitions differ in {sheet.title}")
        periods, duplicates = {}, {}
        for row, label in enumerate(labels, 1):
            if isinstance(label,int) and 1900 < label < 2100:
                key = f"{label}-annual"
            elif re.fullmatch(r"\d{4} Q[1-4]", str(label)):
                key = label.replace(" ", "-")
            else:
                continue
            if key in periods:
                duplicates.setdefault(key, [periods[key]]).append(row)
                continue
            periods[key] = row
        sheets[sheet.title] = {"basis": basis, "title": cleaned(first[0][0]), "series": series["Annual"],
                               "period_rows": periods, "duplicate_period_rows": duplicates, "headers": markers}
    return {"cvm_base_year_note": bases[0], "sheets": sheets}


def inspect(directory):
    sources = json.loads((HERE/"sources.json").read_bytes())
    output = {"notices": NOTICES, "workbooks": {}, "excluded": {}}
    for name, record in sorted(sources.items()):
        path = directory/(name+".xlsx")
        if len(path.read_bytes()) != record["bytes"] or hashlib.sha256(path.read_bytes()).hexdigest() != record["sha256"]:
            raise ValueError(f"Wrong workbook {path}")
        book = openpyxl.load_workbook(path, read_only=True)
        try:
            if name.startswith("breakdown-"):
                output["workbooks"][name] = {**record, **tabs(book)}
            else:
                headers = {}
                for sheet in book.worksheets:
                    if "country" in sheet.title.casefold():
                        headers[sheet.title] = [str(row[0]) for row in sheet.iter_rows(max_col=1, values_only=True)
                                                if re.match(r"Table \d+[ab]?:",str(row[0]))]
                if not headers or any("balance" in x.casefold() for lines in headers.values() for x in lines):
                    raise ValueError("Reinspect partner tables")
                output["excluded"][name] = {**record, "tables":headers}
        finally:
            book.close()
    for case in NOTICES.values():
        old, new = [output["workbooks"][case[k]]["sheets"] for k in ("old","new")]
        for tab, info in old.items():
            if info["basis"] not in case["windows"]:
                continue
            if info["series"] != new[tab]["series"] or info["title"] != new[tab]["title"]:
                raise ValueError(f"Changed triplets or unit description in {tab}")
            first,last = case["windows"][info["basis"]]
            for year in range(first,last+1):
                for suffix in ("annual","Q1","Q2","Q3","Q4"):
                    if not all(f"{year}-{suffix}" in wb[tab]["period_rows"] and
                               f"{year}-{suffix}" not in wb[tab]["duplicate_period_rows"] for wb in (old,new)):
                        raise ValueError(f"Missing period header for {tab}, {year}-{suffix}")
    return output


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--raw", type=Path, default=HERE/"raw")
    parser.add_argument("--out", type=Path, default=HERE/"layout.json")
    args = parser.parse_args()
    args.out.write_text(json.dumps(inspect(args.raw),sort_keys=True,indent=2,ensure_ascii=False)+"\n",encoding="utf-8")
