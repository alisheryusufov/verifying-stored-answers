"""Plot signed ONS balance revisions. Use --extract DIRECTORY to reread the four XLS files."""

import argparse
import hashlib
import json
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.lines import Line2D
from matplotlib.ticker import FuncFormatter


HERE = Path(__file__).resolve().parent
DATA = HERE / "quarterly-revisions.json"
FIGURES = HERE.parent / "figures"
INK, POSITIVE, NEGATIVE = "#182B34", "#126A76", "#AE4A20"
MUTED, RULE = "#445963", "#CBD5D7"


def extract(directory):
    """Re-read the pinned original workbooks and calculate each plotted revision."""
    import xlrd

    data = json.loads(DATA.read_bytes())
    wanted = {edition["sha256"] for panel in data["panels"] for edition in panel["editions"]}
    workbooks = {}
    for file in directory.rglob("*.xls"):
        digest = hashlib.sha256(file.read_bytes()).hexdigest()
        if digest in wanted:
            workbooks[digest] = file
    if set(workbooks) != wanted:
        raise ValueError("Supply all four native XLS editions identified in quarterly-revisions.json.")
    for panel in data["panels"]:
        for role, edition in zip(("old", "new"), panel["editions"], strict=True):
            workbook = xlrd.open_workbook(str(workbooks[edition["sha256"]]), on_demand=True)
            try:
                for observation in panel["values"]:
                    sheet_name, address = observation["cell"].split("!")
                    sheet = workbook.sheet_by_name(sheet_name)
                    letters = address.rstrip("0123456789")
                    row = int(address[len(letters):]) - 1
                    column = 0
                    for letter in letters:
                        column = 26 * column + ord(letter) - ord("A") + 1
                    if str(sheet.cell_value(row, 2)).strip() != panel["ons_series_code"]:
                        raise ValueError(f"Unexpected series at {sheet_name}!C{row + 1}")
                    cell = sheet.cell(row, column - 1)
                    if cell.ctype != xlrd.XL_CELL_NUMBER or not cell.value.is_integer():
                        raise ValueError(f"Expected an integer balance at {observation['cell']}")
                    observation[role] = int(cell.value)
            finally:
                workbook.release_resources()
        for observation in panel["values"]:
            observation["revision"] = observation["new"] - observation["old"]
    return data


def signed(n):
    return f"{n:+,}".replace("-", "−") if n else "0"


def plot(data, output_dir):
    """Every bar is a difference of corresponding published quarterly balance cells."""
    width, height = 122, 61
    styles = {
        "font.family": "DejaVu Sans", "font.size": 8, "text.color": INK,
        "axes.labelcolor": INK, "xtick.color": MUTED, "ytick.color": INK,
        "axes.unicode_minus": True, "pdf.fonttype": 42, "svg.fonttype": "none",
        "svg.hashsalt": "ons-quarterly-revisions-v12", "figure.facecolor": "white",
    }
    output_dir.mkdir(parents=True, exist_ok=True)
    with plt.rc_context(styles):
        fig = plt.figure(figsize=(width / 25.4, height / 25.4))

        def label(x, y, text, **kwargs):
            return fig.text(x / width, 1 - y / height, text, va="center", **kwargs)

        def rule(x1, x2, y):
            fig.add_artist(Line2D([x1 / width, x2 / width], [1 - y / height] * 2,
                                  transform=fig.transFigure, color=RULE, linewidth=0.55))

        for index, (panel, left) in enumerate(zip(data["panels"], (0.6, 63), strict=True)):
            rows = panel["values"]
            if [r["period"] for r in rows] != ["Q1", "Q2", "Q3", "Q4", "Year"]:
                raise ValueError("Incomplete or unordered data")
            deltas = [r["new"] - r["old"] for r in rows]
            if deltas != [r["revision"] for r in rows] or sum(deltas[:4]) != deltas[4]:
                raise ValueError("Cell differences or quarterly-to-annual reconciliation differs")

            label(left, 3.0, "AB"[index], fontsize=9, fontweight="bold", color=MUTED)
            label(left + 4.7, 3.0, panel["series"], fontsize=9.15, fontweight="bold")
            notice = panel["notice"].replace("October", "Oct").replace("February", "Feb")
            label(left, 8.2, f"{panel['balance_year']} balances · {notice} correction",
                  fontsize=7.5, color=MUTED)
            rule(left, left + 57.9, 11.3)
            label(left, 15.0, "Quarterly revision (£m)", fontsize=7.7, fontweight="bold")

            # Signs are encoded by direction from the zero line and by the printed sign.
            # Signed values sit in one aligned column, clear of even the most negative bar.
            bottom, top = 39.9, 18.8
            ax = fig.add_axes([(left + 7.9) / width, 1 - bottom / height,
                               35.0 / width, (bottom - top) / height])
            ticks = ((0, 100, 200), (-4000, -2000, 0, 2000))[index]
            ax.set_xlim(ticks[0], ticks[-1] if index == 0 else 3000)
            ax.set_ylim(3.55, -0.55)
            ax.spines[:].set_visible(False)
            ax.set_yticks(range(4), [r["period"] for r in rows[:4]])
            ax.set_xticks(ticks)
            ax.xaxis.set_major_formatter(FuncFormatter(
                lambda v, _: f"{int(v):,}".replace("-", "−")))
            ax.tick_params(axis="y", length=0, pad=3.5, labelsize=7.4)
            ax.tick_params(axis="x", length=0, pad=2, labelsize=6.9)
            for tick in ticks:
                ax.axvline(tick, color=MUTED if tick == 0 else RULE,
                           linewidth=0.75 if tick == 0 else 0.45, zorder=1, clip_on=False)
            ax.barh(range(4), deltas[:4], height=.54, zorder=2,
                    color=[POSITIVE if delta >= 0 else NEGATIVE for delta in deltas[:4]])

            for q, delta in enumerate(deltas[:4]):
                y = top + (q + .55) * (bottom - top) / 4.10
                label(left + 57.9, y, signed(delta), ha="right", fontsize=8.1)

            year = rows[-1]
            rule(left, left + 57.9, 46.3)
            label(left, 50.8, "Annual revision", fontsize=8.1, fontweight="bold")
            label(left + 57.9, 50.8, signed(year["revision"]), ha="right", fontsize=10,
                  fontweight="bold", color=POSITIVE if year["revision"] > 0 else INK)
            label(left, 56.7, f"Published (£m)   {year['old']:,} → {year['new']:,}",
                  fontsize=7.5, color=MUTED)

        for ext, metadata in (("pdf", {"CreationDate": None, "ModDate": None}),
                              ("svg", {"Date": None})):
            fig.savefig(output_dir / f"quarterly-revisions.{ext}", metadata=metadata, facecolor="white")
        plt.close(fig)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--extract", type=Path, metavar="DIRECTORY",
                        help="regenerate the cell-level JSON from the four archived public ONS workbooks")
    parser.add_argument("--out", type=Path, default=FIGURES)
    args = parser.parse_args()
    if args.extract:
        data = extract(args.extract)
        DATA.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    else:
        data = json.loads(DATA.read_text(encoding="utf-8"))
    plot(data, args.out)


if __name__ == "__main__":
    main()
