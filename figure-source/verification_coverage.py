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
INK, TEAL, RUST, GRID = "#182B34", "#126A76", "#AE4A20", "#B9C6CA"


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
    settings = {"font.family": "DejaVu Sans", "font.size": 7.5, "pdf.fonttype": 42,
                "svg.fonttype": "none", "svg.hashsalt": STEM}
    with mpl.rc_context(settings):
        width, height = 122, 47
        fig = plt.figure(figsize=(width / 25.4, height / 25.4), dpi=150, facecolor="white")
        ax = fig.add_axes((0, 0, 1, 1), xlim=(0, width), ylim=(height, 0))
        ax.set_axis_off()

        def label(x, y, value, **style):
            ax.text(x, y, value, va="center", color=style.pop("color", INK), **style)

        def position(percent):
            return 103 + 0.37 * percent

        for x, title, alignment in ((1, "Release", "left"), (27.5, "Reference", "left"),
                                    (67, "Fields checked", "right"), (96.3, "Change in bytes read", "center")):
            label(x, 3.2, title, ha=alignment, fontsize=7.6, fontweight="bold")
        ax.hlines(7.3, 1, 121.0, colors=GRID, linewidths=0.6)
        ax.hlines(18.9, 1, 67, colors=GRID, linewidths=0.45)
        for tick in (-80, -40, 0, 40):
            x = position(tick)
            ax.vlines(x, 9.2, 38.2, colors=INK if tick == 0 else GRID,
                      linewidths=0.8 if tick == 0 else 0.45, zorder=0)
            label(x, 42.5, ("{:+d}%".format(tick) if tick else "0%").replace("-", "\N{MINUS SIGN}"),
                  ha="center", fontsize=7.0, color=INK)

        previous_release = None
        for row, y in zip(rows, (13.3, 24.5, 34.6), strict=True):
            change = float(100 * Fraction(row["narrow_bytes"] - row["current_bytes"], row["current_bytes"]))
            if row["release"] != previous_release:
                label(1, y, row["release"], fontsize=7.8, fontweight="bold")
            previous_release = row["release"]
            reference = row["reference"].replace("limited replay", "limited\nreplay")
            label(27.5, y, reference, fontsize=7.2, linespacing=1.02)
            label(67, y, f"{row['narrow_fields']:,} / {row['current_fields']:,}", ha="right", fontsize=7.4)
            left, right = sorted((position(0), position(change)))
            color = TEAL if change < 0 else RUST
            ax.barh(y, right - left, left=left, height=5.25, color=color, linewidth=0, zorder=2)
            percent = f"{change:+.1f}%".replace("-", "\N{MINUS SIGN}")
            if right - left >= 14:
                label((left + right) / 2, y, percent, fontsize=7.3, ha="center",
                      fontweight="bold", color="white")
            else:
                label(left - 1.3, y, percent, ha="right", fontsize=7.5,
                      fontweight="bold", color=color)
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
