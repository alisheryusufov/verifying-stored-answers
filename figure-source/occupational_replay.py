"""Draw revised BLS occupation projections and the matched before/after control."""
import argparse
import csv
import hashlib
import json
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path

import matplotlib as mpl
mpl.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.ticker import FixedLocator, FuncFormatter, NullLocator


HERE = Path(__file__).resolve().parent
PINS = {
    "scores.json": "cecd3d6f150926a6d56bdd8f5e35319dc793f521493d2ffa5249bfa0e7b81578",
    "references.json": "3800fe03b4807e8d249cc9005d0fdb97338227d13803f086f9d7d514d6d10999",
}
CONTROL_SHA256 = "db29949c3d230552d202b267768efb31f1aeb98b7129d947d10e7cfdeeb5ceae"
INK, TEAL, RUST, NEUTRAL, GRID = "#182B34", "#126A76", "#AE4A20", "#53666B", "#CFDBDC"
SHORT_TITLES = {
    "11-1011": "Chief executives",
    "11-1021": "General & operations managers",
    "11-2011": "Advertising & promotions managers",
    "11-2021": "Marketing managers",
    "11-2022": "Sales managers",
    "11-3011": "Administrative services managers",
    "11-3021": "IT systems managers",
    "11-3031": "Financial managers",
    "11-3051": "Industrial production managers",
    "11-3061": "Purchasing managers",
    "11-3071": "Transport, storage & distribution",
    "11-3121": "Human resources managers",
    "11-9013": "Farmers, ranchers & ag. managers",
    "11-9021": "Construction managers",
    "11-9031": "Preschool & childcare admins.",
    "11-9032": "Elementary & secondary admins.",
}


def extract(folder, destination):
    sources = {}
    for filename, digest in PINS.items():
        raw = (folder / filename).read_bytes()
        if hashlib.sha256(raw).hexdigest() != digest:
            raise ValueError(f"Unexpected digest for {filename}")
        sources[filename] = json.loads(raw)
    scores = sources["scores.json"]
    references = sources["references.json"]
    pairs = {}
    for entry in scores["field_scores"]:
        pairs[(entry["candidate"], entry["field"])] = entry
    rows = []
    seen = set()
    for index, row in enumerate(scores["official_rows"]):
        field = "current/" + row["id"]
        if field in seen:
            raise ValueError("Duplicate occupation")
        seen.add(field)
        observed = pairs["pooled/normal", field]
        replay = references["replay"]["pooled"][field]
        if observed["actual"] != replay or not (observed["wrong"] and observed["display_wrong"]):
            raise ValueError("Unexpected ordinary pooled result")
        if observed["publisher"] != row["current"] or any(
            pairs[control, field]["wrong"] for control in ("full_rank/normal", "sqlite/normal")
        ):
            raise ValueError("Inconsistent publisher or baseline values")
        if pairs["pooled/normal", "opening/" + row["id"]]["wrong"]:
            raise ValueError("Unexpected opening-edition error")
        rows.append({"pair": 1 + index // 2, "workbook_row": row["row"],
                     "code": row["id"], "occupation": row["title"],
                     "published_thousand_jobs": observed["publisher"],
                     "served_thousand_jobs": repr(observed["actual"]),
                     "replay_thousand_jobs": repr(replay),
                     "reference_thousand_jobs": repr(references["direct"][field])})
    if len(rows) != 16:
        raise ValueError("Expected all 16 occupations")
    with destination.open("w", newline="", encoding="utf-8") as output:
        writer = csv.DictWriter(output, fieldnames=rows[0], lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def extract_control(source, occupations, destination):
    if hashlib.sha256(source.read_bytes()).hexdigest() != CONTROL_SHA256:
        raise ValueError("Control table differs from the archived measurements")
    with source.open(encoding="utf-8", newline="") as handle:
        measurements = list(csv.DictReader(handle))
    with occupations.open(encoding="utf-8", newline="") as handle:
        expected = {row["code"] for row in csv.DictReader(handle)}
    if len(expected) != 16 or len(measurements) != 48:
        raise ValueError("Incomplete occupation panel")
    rows = []
    for method in ("pooled", "full_rank", "sqlite"):
        group = [r for r in measurements if r["method"] == method]
        if len(group) != len(expected) or {r["code"] for r in group} != expected:
            raise ValueError(f"Incomplete method {method}")
        result = {"method": method, "occupations": len(group)}
        for stage, published in (("before", "published_opening"), ("after", "published_revised")):
            wrong = 0
            for r in group:
                value = Decimal(r["current_" + stage])
                target = Decimal(r[published])
                display = value.quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)
                correct = display == target.quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)
                exact = abs(value - target) <= Decimal("1e-9")
                if str(correct) != r[stage + "_display_correct"] or str(exact) != r[stage + "_tolerance_correct"]:
                    raise ValueError("Recomputed classifications differ")
                wrong += int(not correct)
            result[stage + "_wrong"] = wrong
        rows.append(result)
    with destination.open("w", newline="", encoding="utf-8") as out:
        writer = csv.DictWriter(out, fieldnames=list(rows[0]), lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def draw(data, control, figures):
    with data.open(encoding="utf-8", newline="") as handle:
        rows = list(csv.DictReader(handle))
    if len(rows) != 16:
        raise ValueError("Expected all 16 prespecified occupations")
    groups = [rows[i:i+2] for i in range(0, len(rows), 2)]
    with control.open(encoding="utf-8", newline="") as handle:
        counts = {row["method"]: row for row in csv.DictReader(handle)}
    methods = {"pooled": "Pooled matrix", "full_rank": "Full-rank matrix", "sqlite": "SQLite"}
    if counts.keys() != methods.keys() or any(int(row["occupations"]) != 16 for row in counts.values()):
        raise ValueError("Expected matched counts for all 16 occupations on each store")
    figures.mkdir(parents=True, exist_ok=True)
    width, height = (millimeters * 72 / 25.4 for millimeters in (122, 92))
    settings = {"font.family": "DejaVu Sans", "font.size": 8, "text.color": INK,
                "axes.labelcolor": INK, "xtick.color": NEUTRAL, "pdf.fonttype": 42,
                "svg.fonttype": "none", "svg.hashsalt": "ream-occupations-v12"}
    with mpl.rc_context(settings):
        fig = plt.figure(figsize=(width / 72, height / 72), facecolor="white")

        # All layout coordinates are points from the upper left at final printed size.
        def label(x, y, value, *, size=7.7, color=INK, align="left", weight="normal"):
            fig.text(x / width, 1 - y / height, value, ha=align, va="center",
                     fontsize=size, weight=weight, color=color)

        def rule(y, *, color=GRID, linewidth=0.42):
            fig.add_artist(plt.Line2D([2 / width, (width - 2) / width],
                                      [1 - y / height] * 2, transform=fig.transFigure,
                                      color=color, linewidth=linewidth, zorder=0))

        def marker(x, y, symbol, color, *, fill):
            fig.add_artist(plt.Line2D([x / width], [1 - y / height], transform=fig.transFigure,
                                      linewidth=0, marker=symbol, markersize=4.3,
                                      markerfacecolor=color if fill else "white",
                                      markeredgecolor=color, markeredgewidth=0.85))

        label(2, 6, "A", size=9, weight="bold")
        label(14, 6, "Revised 2026 employment projections", size=9, weight="bold")
        label(width - 2, 6, "Thousand jobs", align="right", color=NEUTRAL)
        label(2, 23, "Occupation pair", weight="bold")
        marker(147, 23, "o", TEAL, fill=False)
        label(153, 23, "BLS", weight="bold")
        label(234, 23, "Log scale", align="center", color=NEUTRAL)
        marker(258, 23, "D", RUST, fill=True)
        label(width - 2, 23, "Pooled and replay", align="right", weight="bold")
        rule(30, color=NEUTRAL, linewidth=0.55)

        first, pitch = 41.0, 18.15
        last = first + (len(groups) - 1) * pitch
        left, right = 181, 290
        top, bottom = first - 9, last + 8.6
        ax = fig.add_axes([left / width, 1 - bottom / height, (right - left) / width, (bottom - top) / height],
                          facecolor="none")
        ax.set_xscale("log", base=10)
        ax.set_xlim(26, 3200)
        ax.set_ylim(bottom, top)
        ax.xaxis.set_major_locator(FixedLocator([30, 100, 300, 1000, 3000]))
        ax.xaxis.set_major_formatter(FuncFormatter(lambda x, _: f"{x:,.0f}"))
        ax.xaxis.set_minor_locator(NullLocator())
        ax.tick_params(axis="x", top=False, bottom=True, labelbottom=True, pad=2, length=2,
                       width=0.5, labelsize=7.2)
        ax.set_yticks([])
        for spine in ax.spines.values():
            spine.set_visible(False)
        ax.grid(axis="x", color=GRID, linewidth=0.43)
        for index, pair in enumerate(groups):
            if (len({row["pair"] for row in pair}) != 1
                    or len({row["served_thousand_jobs"] for row in pair}) != 1
                    or any(r["served_thousand_jobs"] != r["replay_thousand_jobs"] for r in pair)):
                raise ValueError("Occupation grouping, stored answer or replay changed")
            pair = sorted(pair, key=lambda r: Decimal(r["published_thousand_jobs"]))
            actual = float(pair[0]["served_thousand_jobs"])
            ends = [float(r["published_thousand_jobs"]) for r in pair]
            if min(ends + [actual]) <= 0:
                raise ValueError("Logarithmic scale requires positive projections")
            y = first + index * pitch
            positions = [y - 4.0, y + 4.0]
            for row, x, row_y in zip(pair, ends, positions, strict=True):
                label(2, row_y, SHORT_TITLES[row["code"]], size=7.4)
                label(169, row_y, f"{x:,.1f}", align="right", color=TEAL, size=7.6)
                ax.plot([x, actual], [row_y, y], color=NEUTRAL, linewidth=0.8, zorder=2)
                ax.plot(x, row_y, linestyle="none", marker="o", markersize=3.9,
                        markeredgecolor=TEAL, markerfacecolor="white", markeredgewidth=0.85, zorder=3)
            ax.plot(actual, y, linestyle="none", marker="D", markersize=3.8, markerfacecolor=RUST,
                    markeredgecolor="white", markeredgewidth=0.4, zorder=4)
            label(width-2, y, f"{actual:,.2f}", align="right", color=RUST, size=7.8, weight="bold")
            if index + 1 < len(groups):
                rule(y + pitch / 2, linewidth=0.32)
        rule(192, color=NEUTRAL, linewidth=0.55)
        label(2, 203, "B", size=9, weight="bold")
        label(14, 203, "Wrong current answers", size=9, weight="bold")
        label(width - 2, 203, "Out of 16 occupations", align="right", color=NEUTRAL)
        columns = (165, 248, 322)
        label(2, 219, "Current query", weight="bold")
        for (method, name), x in zip(methods.items(), columns, strict=True):
            label(x, 219, name, size=7.65, weight="bold", align="center")
        rule(225)
        for key, name, y in (("before_wrong", "Before revision", 235), ("after_wrong", "After revision", 250)):
            label(2, y, name)
            for method, x in zip(methods, columns, strict=True):
                count = int(counts[method][key])
                if not 0 <= count <= 16:
                    raise ValueError("Invalid number of wrong answers")
                label(x, y, str(count), size=8.2, color=RUST if count else INK, align="center",
                      weight="bold" if count else "normal")
        rule(258, linewidth=0.45)
        for ext in ("pdf", "svg"):
            meta = {"Creator": "ReAM occupational transfer figure"}
            if ext == "pdf":
                meta.update({"CreationDate": None, "ModDate": None})
            else:
                meta.update({"Date": None,
                             "Description": "Revised projections and shared pooled reads for eight occupation "
                                            "pairs, followed by incorrect current reads before and after the revision."})
            fig.savefig(figures / ("occupational-replay."+ext), facecolor="white", metadata=meta)
        plt.close(fig)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--records", type=Path, help="Verified transfer run output; regenerate and check the CSV.")
    parser.add_argument("--data", type=Path, default=HERE / "occupational-replay.csv")
    parser.add_argument("--control", type=Path, default=HERE / "occupational-current-control.csv")
    parser.add_argument("--control-fields", type=Path, help="Regenerate counts from the archived matched fields.csv.")
    parser.add_argument("--figures", type=Path, default=HERE.parent / "figures")
    args = parser.parse_args()
    if args.records:
        extract(args.records, args.data)
    if args.control_fields:
        extract_control(args.control_fields, args.data, args.control)
    draw(args.data, args.control, args.figures)
