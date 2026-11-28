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
INK, TEAL, RUST, NEUTRAL, GRID = "#172B3A", "#126B75", "#A44826", "#405264", "#CFD9DC"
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
    settings = {"font.family": "DejaVu Sans", "font.size": 8.0, "text.color": INK,
                "axes.labelcolor": INK, "xtick.color": NEUTRAL, "ytick.color": NEUTRAL,
                "pdf.fonttype": 42, "svg.fonttype": "none", "svg.hashsalt": "ream-occ-matched-v8",
                "axes.spines.top": False, "axes.spines.right": False,
                "axes.spines.left": False}
    with mpl.rc_context(settings):
        fig = plt.figure(figsize=(122 / 25.4, 92 / 25.4), facecolor="white")
        ax = fig.add_axes([0.420, 0.317, 0.540, 0.578])
        ax.set_xscale("log", base=10)
        ax.set_xlim(24, 2990)
        ax.set_ylim(-0.45, 7.8)
        ticks = [30, 100, 300, 1000, 2500]
        ax.xaxis.set_major_locator(FixedLocator(ticks))
        ax.xaxis.set_major_formatter(FuncFormatter(lambda x, pos: f"{x:,.0f}"))
        ax.xaxis.set_minor_locator(NullLocator())
        ax.grid(axis="x", color=GRID, linewidth=0.5, zorder=0)
        ax.spines["bottom"].set_color(NEUTRAL)
        ax.spines["bottom"].set_linewidth(0.7)
        ax.tick_params(axis="x", width=0.7, length=2.5, pad=3, labelsize=7.7)
        ax.tick_params(axis="y", left=False, labelleft=False)
        ax.set_xlabel("2026 employment (thousand jobs, log scale)", labelpad=5)

        def publisher_marker(a, x, y, transform):
            a.plot(x, y, ls="none", marker="o", markersize=4.5,
                   markeredgecolor=TEAL, markeredgewidth=1.15, markerfacecolor="white",
                   transform=transform, clip_on=False, zorder=3)

        def replay_marker(a, x, y, transform):
            a.plot(x, y, ls="none", marker="D", markersize=3.9,
                   markeredgecolor="white", markeredgewidth=0.40, markerfacecolor=RUST,
                   transform=transform, clip_on=False, zorder=4)

        for i, (a, b) in enumerate(groups):
            if a["pair"] != b["pair"] or a["served_thousand_jobs"] != b["served_thousand_jobs"]:
                raise ValueError("Invalid shared-key pair")
            if any(item["served_thousand_jobs"] != item["replay_thousand_jobs"] for item in (a, b)):
                raise ValueError("Stored value and replay disagree")
            ends = [float(item["published_thousand_jobs"]) for item in (a, b)]
            served = float(a["served_thousand_jobs"])
            if min(ends + [served]) <= 0:
                raise ValueError("Logarithmic scale requires positive projections")
            y = 7-i
            ax.hlines(y, min(ends), max(ends), color=NEUTRAL, linewidth=0.9, zorder=2)
            publisher_marker(ax, ends, [y, y], ax.transData)
            replay_marker(ax, served, y, ax.transData)
            low, high = sorted((a, b), key=lambda row: float(row["published_thousand_jobs"]))
            fig.text(.010, ax.get_position().y0 + ax.get_position().height * (y + .45) / 8.25,
                     SHORT_TITLES[low["code"]] + "\n" + SHORT_TITLES[high["code"]],
                     ha="left", va="center", fontsize=7.5, linespacing=1.05)
            if i == 0:
                for value, word, color, anchor in ((ends[0], "296.8", TEAL, "center"),
                                                   (served, "1,382.55", RUST, "right"),
                                                   (ends[1], "2,468.3", TEAL, "center")):
                    if abs(Decimal(word.replace(",", ""))-Decimal(str(value))) > Decimal("1e-8"):
                        raise ValueError("Annotated example changed")
                    ax.annotate(word, (value, y), xytext=(0, 5), textcoords="offset points",
                                fontsize=7.5, ha=anchor, va="bottom", color=color)
        fig.text(.010, .963, "A   Revised projections", weight="bold", fontsize=8, va="center")
        publisher_marker(ax, .425, .963, fig.transFigure)
        fig.text(.440, .963, "BLS projection", fontsize=7.7, va="center")
        replay_marker(ax, .658, .963, fig.transFigure)
        fig.text(.674, .963, "Pooled service and replay", fontsize=7.7, va="center")

        ax.plot([.010, .985], [.208, .208], color=GRID, lw=.7, transform=fig.transFigure, clip_on=False)
        fig.text(.010, .175, "B   Wrong current answers (out of 16 occupations)", weight="bold",
                 fontsize=8, va="center")
        stages = (("before_wrong", "Before revision", .069), ("after_wrong", "After revision", .024))
        for _, label, y in stages:
            fig.text(.018, y, label, fontsize=7.6, va="center")
        for (method, label), x in zip(methods.items(), (.460, .717, .920), strict=True):
            fig.text(x, .121, label, ha="center", va="center", fontsize=7.7)
            for column, _, y in stages:
                count = int(counts[method][column])
                if not 0 <= count <= 16:
                    raise ValueError("Invalid number of wrong answers")
                fig.text(x, y, str(count), ha="center", va="center", fontsize=8,
                         color=RUST if count else INK, weight="bold" if count else "normal")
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
