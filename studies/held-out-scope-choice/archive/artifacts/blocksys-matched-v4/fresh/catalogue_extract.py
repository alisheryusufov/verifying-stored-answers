"""Project the pinned native releases into candidate inputs or postcommit publisher outcomes."""
import argparse
from decimal import Decimal
import hashlib
import json
from pathlib import Path

import openpyxl

HERE = Path(__file__).resolve().parent


def read_tick(value):
    if value is None or isinstance(value, (str, bool)):
        return None
    number = Decimal(str(value))
    if not number.is_finite() or number != number.to_integral_value():
        raise ValueError(f"Native number requires a finer publication tick: {value!r}")
    return int(number)


def extract_cells(layout, episode, raw, role):
    case = layout["notices"][episode]
    values = {"old": {}, "new": {}}
    years = {}
    for vintage in values:
        name = case[vintage]
        spec = layout["workbooks"][name]
        path = raw/(name+".xlsx")
        payload = path.read_bytes()
        if len(payload) != spec["bytes"] or hashlib.sha256(payload).hexdigest() != spec["sha256"]:
            raise ValueError(f"Wrong edition: {path.name}")
        book = openpyxl.load_workbook(path, read_only=True, data_only=True)
        try:
            for tab, table in spec["sheets"].items():
                basis = table["basis"]
                if basis not in case["windows"]:
                    continue
                start, end = case["windows"][basis]
                selected = {}
                for year in range(start,end+1):
                    periods = [f"{year}-Q{q}" for q in range(1,5)]
                    annual = f"{year}-annual"
                    for group in table["series"]:
                        tag = f"{basis}-{group['cdids'][2]}-"
                        years[tag+annual] = [tag+q for q in periods]
                    if role == "publisher":
                        periods.append(annual)
                    selected.update({table["period_rows"][period]:period for period in periods})
                sheet = book[tab]
                first = min(selected)
                for line, cells in enumerate(sheet.iter_rows(min_row=first,max_row=max(selected)),first):
                    period = selected.get(line)
                    if period is None:
                        continue
                    native_label = cells[0].value
                    expect = str(native_label) + "-annual" if isinstance(native_label,int) else str(native_label).replace(" ","-")
                    if expect != period:
                        raise ValueError(f"Native period changed: {name} {tab} {line}")
                    for group in table["series"]:
                        key = f"{basis}-{group['cdids'][2]}-{period}"
                        if key in values[vintage]:
                            raise ValueError(f"Repeated native question: {key}")
                        e, i, b = group["columns"]
                        if role == "operands":
                            values[vintage][key] = [read_tick(cells[c-1].value) for c in (e,i)]
                        else:
                            values[vintage][key] = read_tick(cells[b-1].value)
        finally:
            book.close()
    vintages = {v: {"file":case[v]+".xlsx","sha256":layout["workbooks"][case[v]]["sha256"],
                    "cvm_base_year_note":layout["workbooks"][case[v]]["cvm_base_year_note"]}
                for v in values}
    if set(values["old"]) != set(values["new"]):
        raise ValueError("Edition question sets differ")
    if role == "publisher":
        result = {"id":episode,"vintages":vintages,"missing":{}}
        for v, cells in values.items():
            result[v] = {k:n for k,n in cells.items() if n is not None}
            result["missing"][v] = sorted(k for k,n in cells.items() if n is None)
        return result
    admitted, excluded, edited = {}, {}, []
    for key in values["old"]:
        why = [f"{v}_missing_{name}" for v, cells in values.items()
               for name, amount in zip(("exports","imports"), cells[key], strict=True) if amount is None]
        if why:
            excluded[key] = why
            continue
        pair = {v:cells[key] for v,cells in values.items()}
        admitted[key] = pair
        if pair["old"] != pair["new"]:
            edited.append(key)
    aggregates = {k:qs for k,qs in years.items() if all(q in admitted for q in qs)}
    return {"id":episode, "unit":"GBP_million", "precision":1,"scale":65536,"periods":admitted,
            "edited":sorted(edited),"protected":[],"aggregates":aggregates,"exclusions":excluded,
            "candidate_component_years":len(years),"incomplete_years":sorted(set(years)-set(aggregates)),
            "vintages":vintages}


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("mode",choices=("operands","publisher"))
    p.add_argument("--episode",required=True)
    p.add_argument("--raw",type=Path,required=True)
    p.add_argument("--out",type=Path,required=True)
    args = p.parse_args()
    spec = json.loads((HERE/"layout.json").read_bytes())
    result = extract_cells(spec, args.episode, args.raw, args.mode)
    args.out.mkdir(parents=True,exist_ok=True)
    with (args.out/(args.mode+".json")).open("x",encoding="utf-8",newline="\n") as out:
        json.dump(result,out,sort_keys=True,separators=(",",":"),allow_nan=False)
        out.write("\n")
