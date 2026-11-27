"""Plot logical work for a narrow and an all-current verification on two releases."""
import argparse
from fractions import Fraction
import hashlib
import json
from pathlib import Path

import matplotlib as mpl
mpl.use("Agg")
from matplotlib import pyplot as plt


HERE = Path(__file__).resolve().parent
STEM = "verification-coverage"
PINS = {
    "results/corrections/summary.json": "c555e8c134117861a1888f68ac06f92e4ff4f32961f2b963a556fcec8b14dafb",
    "results/corrections/2016-07-28-checks.json": "b8a70152dd40c55c1e1bd5f7c73058984a20362f534dd0e66d6d4674f76afb05",
    "results/fresh/scores.json": "4e4703b1cc3b8844a621baeefd9a974dc7bea04f5fe56febe2021858aac5264f",
}
INK, TEAL, RUST, GRID = "#172B3A", "#126B75", "#A44826", "#CFD9DC"


def unique(rows, **filters):
    result, = (r for r in rows if all(r[k] == v for k, v in filters.items()))
    return result


def extract(base):
    inputs = {}
    for key, digest in PINS.items():
        content = (base / key).read_bytes()
        if hashlib.sha256(content).hexdigest() != digest:
            raise ValueError(f"Unexpected source identity: {key}")
        inputs[key] = json.loads(content)
    census = unique(inputs["results/corrections/summary.json"], date="2016-07-28")
    qna = inputs["results/corrections/2016-07-28-checks.json"]["decisions"]
    narrow = unique(qna, policy="quarter_only", scope="extended")
    full = unique(qna, policy="quarter_only", scope="current")
    errors = census["full"]["policies"]["quarter_only"]
    rows = [dict(release="July 2016", reference="Integer", narrow_fields=narrow["fields"],
                 current_fields=full["fields"], errors_found=errors["caught"], wrong=errors["wrong"],
                 narrow_bytes=narrow["read_bytes_shared_discovery"],
                 current_bytes=full["read_bytes_shared_discovery"] - full["discovery_bytes"])]
    if (errors["false_flags"] or errors["missed"] or not census["full"]["witness"]
            or rows[0]["current_bytes"] - rows[0]["narrow_bytes"] != census["standalone_read_saving"]):
        raise ValueError("Unexpected QNA comparison")
    trade = inputs["results/fresh/scores.json"]
    for method, label in (("integer", "Integer"), ("dependency_replay", "Dependency-limited replay")):
        narrow = unique(trade, policy="quarter_only", scope="edited_years", reference=method)
        full = unique(trade, policy="quarter_only", scope="all_current", reference=method)
        if narrow["missed"] or narrow["false_flags"] or set(narrow["caught"]) != set(full["caught"]):
            raise ValueError("Unexpected trade comparison")
        rows.append(dict(release="March 2026", reference=label, narrow_fields=narrow["requested"],
                         current_fields=full["requested"], errors_found=len(narrow["caught"]),
                         wrong=narrow["wrong"], narrow_bytes=narrow["total_numeric_bytes_read"],
                         current_bytes=full["total_numeric_bytes_read"] - full["discovery_bytes"]))
    return {"source_sha256": PINS, "accounting": "stand-alone; fresh verification cache after discovery", "rows": rows}


def draw(data, out):
    rows = data["rows"]
    if [r["reference"] for r in rows] != ["Integer", "Integer", "Dependency-limited replay"]:
        raise ValueError("Unexpected references")
    if any(r["errors_found"] != r["wrong"] or not 0 < r["narrow_fields"] < r["current_fields"] for r in rows):
        raise ValueError("Expected effective strict subsets")
    settings = {"font.family": "DejaVu Sans", "font.size": 8, "pdf.fonttype": 42,
                "svg.fonttype": "none", "svg.hashsalt": STEM}
    with mpl.rc_context(settings):
        fig = plt.figure(figsize=(122 / 25.4, 58 / 25.4), dpi=120, facecolor="white")
        ax = fig.add_axes((0, 0, 1, 1), xlim=(0, 122), ylim=(58, 0))
        ax.set_axis_off()

        def label(x, y, msg, **styles):
            ax.text(x, y, msg, va="center", color=styles.pop("color", INK), **styles)

        def px(change):
            return 89.0 + 0.345 * change

        label(0.7, 3.4, "Reference", fontweight="bold", fontsize=7.7)
        label(52.6, 3.4, "Fields checked", ha="right", fontweight="bold", fontsize=7.7)
        label(71.3, 3.4, "Change in logical bytes read", fontweight="bold", fontsize=7.7)
        ax.plot([0.7, 121.2], [7, 7], color=GRID, lw=.55)
        ax.plot([0.7, 121.2], [25.2, 25.2], color=GRID, lw=.55)
        ticks = [-80, -40, 0, 40]
        for tick in ticks:
            ax.plot([px(tick), px(tick)], [10.0, 48.5], color=INK if tick == 0 else GRID,
                    lw=.75 if tick == 0 else .45, zorder=0)
            label(px(tick), 53.4, f"{tick:+d}%".replace("-", "−") if tick else "0%",
                  ha="center", fontsize=7.5)
        label(0.7, 12.2, "July 2016 correction", fontweight="bold", fontsize=8.4)
        label(0.7, 30.2, "March 2026 scheduled revision", fontweight="bold", fontsize=8.4)
        for row, y in zip(rows, [19.5, 38.0, 46.1], strict=True):
            change = float(100 * Fraction(row["narrow_bytes"] - row["current_bytes"], row["current_bytes"]))
            color = TEAL if change < 0 else RUST
            label(1.9, y, row["reference"], fontsize=7.7)
            label(52.6, y, f"{row['narrow_fields']:,} / {row['current_fields']:,}", ha="right", fontsize=7.7)
            ax.plot([px(0), px(change)], [y, y], lw=2.5, color=color, solid_capstyle="butt")
            ax.plot(px(change), y, marker="o" if change < 0 else "D", color=color, ms=4.2)
            label(121.2, y, f"{change:+.1f}%".replace("-", "−"), ha="right",
                  color=color, fontsize=8.3, fontweight="bold")
        out.mkdir(parents=True, exist_ok=True)
        for ext in ("pdf", "svg"):
            meta = {"Title": "Logical verification reads for targeted and all-current checks"}
            if ext == "pdf":
                meta.update(CreationDate=None, ModDate=None)
            else:
                meta["Date"] = None
            fig.savefig(out / f"{STEM}.{ext}", metadata=meta, facecolor="white")
        plt.close(fig)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--records", type=Path, help="Extracted verification-studies.zip root")
    parser.add_argument("--data", type=Path, default=HERE / (STEM + ".json"))
    parser.add_argument("--out", type=Path, default=HERE.parent / "figures")
    args = parser.parse_args()
    if args.records:
        args.data.write_text(json.dumps(extract(args.records), indent=2) + "\n", encoding="utf-8")
    draw(json.loads(args.data.read_bytes()), args.out)
