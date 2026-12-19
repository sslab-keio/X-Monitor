"""Draw Memcached throughput and read latency from a Figure 5 or Figure 11 experiment."""
import argparse
import csv
import math
from pathlib import Path
import statistics

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import Patch

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data/fig11"
OUT = ROOT / "figures/out"
GROUPS = ("kernel", "user")
SERIES = [
    ("No Monitoring", "baseline", "#FEF9D9"),
    ("Netdata 1000 ms", "netdata-default-1000ms", "#164863"),
    ("Netdata 100 ms", "netdata-default-100ms", "#427D9D"),
    ("Netdata 100 ms (nice)", "netdata-nice-100ms", "#9BBEC8"),
    ("Netdata 100 ms (FIFO)", "netdata-fifo-100ms", "#DDF2FD"),
    ("X-Monitor 100 ms", "xmonitor-indirectcopy-100ms", "#950101"),
]
METRICS = [
    ("qps", 1000, "Tput (K QPS)", "Throughput"),
    ("read_avg_us", 1, "Latency (μs)", "Latency (Average)"),
    ("read_p99_us", 1000, "Latency (ms)", "Latency (99th percentile)"),
]


def config_name(prefix, group):
    return prefix if prefix == "baseline" else f"{prefix}-{group}"


def load_results(path, groups=GROUPS, series=SERIES, metrics=METRICS):
    trials = {config_name(prefix, group): {} for group in groups for _, prefix, _ in series}
    with path.open(newline="") as stream:
        for row in csv.DictReader(stream):
            name = row["config"]
            if name not in trials:  # Older runs also measured direct copy.
                continue
            trial = int(row["trial"])
            if trial in trials[name]:
                raise ValueError(f"Duplicate {name} trial {trial}")
            values = {}
            for field, divisor, _, _ in metrics:
                value = float(row[field]) / divisor
                if not math.isfinite(value) or value <= 0:
                    raise ValueError(f"Invalid {field} for {name} trial {trial}")
                values[field] = value
            trials[name][trial] = values

    for name, runs in trials.items():
        if sorted(runs) != [1, 2, 3, 4, 5]:
            raise ValueError(f"{path}: expected trials 1–5 for {name}, got {sorted(runs)}")
    return trials


def plot_panel(ax, trials, metric, error_bar, groups, series):
    field, _, ylabel, caption = metric
    centers = []
    print(f"\n{caption}  (mean ± {error_bar})")
    for group_index, group in enumerate(groups):
        start = group_index * (len(series) + 1.5)
        centers.append(start + (len(series) - 1) / 2)
        for i, (_, prefix, color) in enumerate(series):
            name = config_name(prefix, group)
            values = [row[field] for row in trials[name].values()]
            mean = statistics.mean(values)
            err = statistics.stdev(values)
            if error_bar == "sem":
                err /= math.sqrt(len(values))
            if i == 0:
                baseline = mean
            print(f"{name:38} {mean:8.3f} ± {err:6.3f}  "
                  f"{(mean / baseline - 1):+.2%}  n={len(values)}")
            ax.bar(start + i, mean, width=1, color=color, edgecolor="black",
                   linewidth=0.8, yerr=err, capsize=2.5,
                   error_kw={"elinewidth": 1, "capthick": 1, "zorder": 4})
        ax.hlines(baseline, start - 0.75, start + len(series) - 0.25,
                  color="black", linestyle="--", linewidth=1.1, zorder=3)
    labels = ["Memcached"] if len(groups) == 1 else ["(α) Kernel metrics", "(β) User metrics"]
    ax.set_xticks(centers, labels)
    ax.set_ylabel(ylabel)
    ax.set_xlabel(caption, labelpad=9)
    ax.set_axisbelow(True)
    ax.grid(axis="y", linestyle="--", alpha=0.45)
    ax.margins(x=0.02, y=0.12)
    ax.set_ylim(bottom=0)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--claim", type=int, choices=(1, 3))
    parser.add_argument("--run", help="Run directory name within the selected dataset (default: newest)")
    parser.add_argument("--error-bar", choices=["std", "sem"], default="std")
    args = parser.parse_args()
    data, out = DATA, OUT
    groups, series, metrics = GROUPS, SERIES, METRICS
    if args.claim:
        data = ROOT / f"data/claim{args.claim}"
        out /= f"claim{args.claim}"
    if args.claim == 1:
        data /= "monitoring-interference"
        groups = ("user",)
        metrics = [m for m in METRICS if m[0] != "read_avg_us"]
        series = [s for s in SERIES if s[1] in ("baseline", "netdata-default-100ms")]
    path = (data / args.run / "results.csv" if args.run else
            max(data.glob("????????-??????/results.csv"), default=None))
    if not path or not path.is_file():
        parser.error(f"No results.csv found for {args.run or 'latest run'} under {data}")
    print(f"Input: {path}")
    try:
        trials = load_results(path, groups, series, metrics)
    except (ValueError, KeyError, TypeError) as exc:
        parser.error(str(exc))

    out.mkdir(parents=True, exist_ok=True)
    plt.rcParams.update({"font.size": 11, "axes.labelsize": 13, "pdf.fonttype": 42})
    if args.claim == 1:
        fig, axes = plt.subplots(1, 2, figsize=(5.8, 2.7))
        fig.subplots_adjust(left=0.13, right=0.98, bottom=0.27, top=0.8, wspace=0.48)
    else:
        fig, axes = plt.subplots(1, len(metrics), figsize=(14, 3.75))
        fig.subplots_adjust(left=0.055, right=0.99, bottom=0.21, top=0.845, wspace=0.26)
    for ax, metric in zip(axes, metrics):
        plot_panel(ax, trials, metric, args.error_bar, groups, series)
    handles = [Patch(facecolor=color, edgecolor="black", label=label)
               for label, _, color in series]
    fig.legend(handles=handles, loc="upper center", ncol=len(handles),
               frameon=False, handlelength=1.5, columnspacing=1.25)
    output = out / ("fig5.pdf" if args.claim == 1 else "fig11.pdf")
    fig.savefig(output, bbox_inches="tight", pad_inches=0.05)
    print(f"Saved {output}")
    plt.close(fig)


if __name__ == "__main__":
    main()
