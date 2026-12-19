import argparse
from pathlib import Path
import bisect
import math
import matplotlib.pyplot as plt
from matplotlib.gridspec import GridSpec, GridSpecFromSubplotSpec

ROOT = Path(__file__).resolve().parents[1]

BACKENDS = [500, 1000, 2000]
METRIC_TYPES = ["kernel", "user"]

TARGET_MS_LIST = [10.0, 20.0]
BREAK_LEFT_MAX = 30.0

SERIES = [
    ("netdata-default", "Netdata", "#E69F00", 2.0),
    ("netdata-nice", "Netdata (nice)", "#0072B2", 2.0),
    ("netdata-fifo", "Netdata (fifo)", "#CC79A7", 3.5),
    ("xmonitor-normal", "X-Monitor", "#009E73", 2.0),
]


def extract_latency_from_csv(path, value_index=2):
    values = []

    with open(path, "r") as f:
        for line in f:
            parts = line.strip().split(",")
            if len(parts) <= value_index:
                continue
            try:
                values.append(int(parts[value_index]))
            except ValueError:
                continue

    if not values:
        raise RuntimeError(f"Unable to extract latency from {path}")

    return values


def make_cdf(values):
    xs = sorted(values)
    n = len(xs)
    ys = [(i + 1) / n for i in range(n)]
    return xs, ys


def percentile_at_threshold(sorted_values, threshold):
    count = bisect.bisect_right(sorted_values, threshold)
    return count / len(sorted_values)


def format_percent_label(v):
    return f"{int(round(v * 100))}%"


def make_small_window_around_max(max_ms, window_width_ms=10.0):
    half_width = window_width_ms / 2.0
    return max_ms - half_width, max_ms + half_width


def draw_vertical_squiggle_axes(
    ax,
    x_axes,
    y0=0.0,
    y1=1.0,
    width_px=4.0,
    waves=6,
    linewidth=1,
):
    fig = ax.figure
    fig.canvas.draw()

    bbox = ax.get_window_extent()
    width_axes = width_px / bbox.width

    ys = [y0 + (y1 - y0) * i / 400.0 for i in range(401)]
    xs = [
        x_axes
        + width_axes
        * math.sin(2.0 * math.pi * waves * (y - y0) / (y1 - y0))
        for y in ys
    ]

    ax.plot(
        xs,
        ys,
        transform=ax.transAxes,
        color="k",
        linewidth=linewidth,
        clip_on=False,
    )


def load_panel_data(data_dir, backend, metric_type):
    data = {}

    for series_key, label, color, linewidth in SERIES:
        lat_us = extract_latency_from_csv(
            data_dir / f"{series_key}-{backend}-{metric_type}.csv"
        )
        lat_ms = sorted([v / 1000.0 for v in lat_us])
        x, y = make_cdf(lat_ms)

        data[series_key] = {
            "label": label,
            "color": color,
            "linewidth": linewidth,
            "lat_ms": lat_ms,
            "x": x,
            "y": y,
        }

    return data


def add_panel_xlabel(fig, ax1, ax3):
    bbox1 = ax1.get_position()
    bbox3 = ax3.get_position()

    center_x = (bbox1.x0 + bbox3.x1) / 2.0
    y = bbox1.y0 - 0.035

    fig.text(
        center_x,
        y,
        "Monitoring latency [ms]",
        ha="center",
        va="top",
        fontsize=11,
    )


def add_panel_caption(fig, ax1, ax3, panel_label):
    bbox1 = ax1.get_position()
    bbox3 = ax3.get_position()

    center_x = (bbox1.x0 + bbox3.x1) / 2.0
    y = bbox1.y0 - 0.085

    fig.text(
        center_x,
        y,
        panel_label,
        ha="center",
        va="top",
        fontsize=11,
    )


def plot_panel(fig, outer_spec, data, panel_label):

    netdata_lat = data["netdata-default"]["lat_ms"]
    nice_lat = data["netdata-nice"]["lat_ms"]

    target_pcts = [
        (target_ms, percentile_at_threshold(netdata_lat, target_ms))
        for target_ms in TARGET_MS_LIST
    ]

    y_tick_values = [0.4] + [pct for _, pct in target_pcts] + [1.0]
    y_tick_labels = (
        ["40%"]
        + [format_percent_label(pct) for _, pct in target_pcts]
        + ["100%"]
    )

    netdata_max_ms = max(netdata_lat)
    nice_max_ms = max(nice_lat)

    use_three_groups = nice_max_ms > BREAK_LEFT_MAX

    if use_three_groups:
        inner = GridSpecFromSubplotSpec(
            1,
            3,
            subplot_spec=outer_spec,
            width_ratios=[4.8, 1.6, 1.6],
            wspace=0.05,
        )
        ax1 = fig.add_subplot(inner[0, 0])
        ax2 = fig.add_subplot(inner[0, 1], sharey=ax1)
        ax3 = fig.add_subplot(inner[0, 2], sharey=ax1)
        axes = [ax1, ax2, ax3]
    else:
        inner = GridSpecFromSubplotSpec(
            1,
            2,
            subplot_spec=outer_spec,
            width_ratios=[6.4, 1.6],
            wspace=0.05,
        )
        ax1 = fig.add_subplot(inner[0, 0])
        ax2 = None
        ax3 = fig.add_subplot(inner[0, 1], sharey=ax1)
        axes = [ax1, ax3]

    handles = []

    for ax in axes:
        for series_key, label, color, linewidth in SERIES:
            item = data[series_key]
            line, = ax.plot(
                item["x"],
                item["y"],
                linewidth=item["linewidth"],
                color=item["color"],
                label=item["label"],
            )
            if ax is ax1:
                handles.append(line)

    ax1.set_xlim(-1.0, BREAK_LEFT_MAX)
    ax1.set_ylim(0.4, 1.008)

    for target_ms, pct in target_pcts:
        if target_ms <= BREAK_LEFT_MAX:
            ax1.vlines(
                target_ms,
                0.4,
                pct,
                linestyle="--",
                linewidth=1.0,
                color="0.5",
            )
            ax1.hlines(
                pct,
                0,
                target_ms,
                linestyle="--",
                linewidth=1.0,
                color="0.5",
            )
            ax1.plot(
                target_ms,
                pct,
                marker="o",
                markersize=4,
                color="black",
            )

    ax1.set_xticks([0, 10, 20, 30])
    ax1.set_yticks(y_tick_values)
    ax1.set_yticklabels(y_tick_labels)

    if use_three_groups:
        group2_xmin, group2_xmax = make_small_window_around_max(nice_max_ms)
        ax2.set_xlim(group2_xmin, group2_xmax)
        ax2.set_xticks([nice_max_ms])
        ax2.set_xticklabels([str(int(round(nice_max_ms)))])
        ax2.vlines(
            nice_max_ms,
            0.4,
            1.0,
            linestyle="--",
            linewidth=1.0,
            color="0.5",
        )
        ax2.plot(
            nice_max_ms,
            1.0,
            marker="o",
            markersize=4,
            color="black",
        )

    group3_xmin, group3_xmax = make_small_window_around_max(netdata_max_ms)
    ax3.set_xlim(group3_xmin, group3_xmax)
    ax3.set_xticks([netdata_max_ms])
    ax3.set_xticklabels([str(int(round(netdata_max_ms)))])
    ax3.vlines(
        netdata_max_ms,
        0.4,
        1.0,
        linestyle="--",
        linewidth=1.0,
        color="0.5",
    )
    ax3.plot(
        netdata_max_ms,
        1.0,
        marker="o",
        markersize=4,
        color="black",
    )

    if use_three_groups:
        ax1.spines["right"].set_visible(False)
        ax2.spines["left"].set_visible(False)
        ax2.spines["right"].set_visible(False)
        ax3.spines["left"].set_visible(False)

        ax2.tick_params(left=False, labelleft=False)
        ax3.tick_params(left=False, labelleft=False)

        draw_vertical_squiggle_axes(ax1, 1.0)
        draw_vertical_squiggle_axes(ax2, 0.0)
        draw_vertical_squiggle_axes(ax2, 1.0)
        draw_vertical_squiggle_axes(ax3, 0.0)
    else:
        ax1.spines["right"].set_visible(False)
        ax3.spines["left"].set_visible(False)
        ax3.tick_params(left=False, labelleft=False)

        draw_vertical_squiggle_axes(ax1, 1.0)
        draw_vertical_squiggle_axes(ax3, 0.0)

    add_panel_xlabel(fig, ax1, ax3)
    add_panel_caption(fig, ax1, ax3, panel_label)

    return handles


def plot_claim1(data_dir):
    values = extract_latency_from_csv(data_dir / "netdata-default-2000-user.csv")
    x = sorted(v / 1000 for v in values)
    n = len(x)
    # Plot the tail just before each observation, including the last sample.
    y = [(n - i) / n for i in range(n)]
    thresholds = (10, 50, 100)
    tail = [(t, (n - bisect.bisect_right(x, t)) / n) for t in thresholds]
    maximum = x[-1]
    left_max = 120
    window = make_small_window_around_max(maximum, 80)
    broken = window[0] > left_max

    plt.rcParams.update({"font.size": 11, "pdf.fonttype": 42})
    if broken:
        fig, (left, right) = plt.subplots(
            1, 2, figsize=(5, 2), sharey=True, gridspec_kw={"width_ratios": [4, 1]}
        )
    else:
        fig, left = plt.subplots(figsize=(5, 2))
        right = left
    fig.subplots_adjust(left=0.16, right=0.97, bottom=0.26, top=0.84, wspace=0.05)

    for ax in fig.axes:
        ax.plot(x, y, linewidth=3, color="#E69F00", label="Netdata")
    left.set_xlim(-1, left_max if broken else max(left_max, maximum + 10))
    left.set_xticks([0, *thresholds])
    left.set_ylabel("P(latency > x)")
    left.legend(loc="upper center", bbox_to_anchor=(0.63, 1), frameon=False, borderaxespad=0)

    # Keep the upper tick and threshold labels legible across repeated runs.
    top = max(0.5, math.ceil((tail[0][1] + 0.04) * 10) / 10)
    ticks = [top]
    for t, pct in tail:
        left.vlines(t, 0, pct, color="0.5", linestyle="--", linewidth=1)
        left.hlines(pct, 0, t, color="0.5", linestyle="--", linewidth=1)
        left.plot(t, pct, "ko", markersize=6)
        if ticks[-1] - pct >= 0.1 * top:
            ticks.append(pct)
        print(f"P(latency > {t} ms) = {pct:.2%}")
    left.set_yticks(ticks, [format_percent_label(v) for v in ticks])
    left.set_ylim(0, top)

    if broken:
        right.set_xlim(*window)
        right.set_xticks([maximum], [str(round(maximum))])
        left.spines["right"].set_visible(False)
        right.spines["left"].set_visible(False)
        right.tick_params(left=False, labelleft=False)
        draw_vertical_squiggle_axes(left, 1, width_px=6, waves=3)
        draw_vertical_squiggle_axes(right, 0, width_px=6, waves=3)
    elif maximum > 115:
        left.set_xticks([0, *thresholds, round(maximum)])
    right.vlines(maximum, 0, 1 / n, color="0.5", linestyle="--", linewidth=1)
    right.plot(maximum, 1 / n, "ko", markersize=6, clip_on=False)
    print(f"Maximum latency = {maximum:.3f} ms (n={n})")
    fig.text(0.5, 0.04, "Monitoring latency [ms]", ha="center")
    return fig


def plot_full(data_dir):
    plt.rcParams.update({
        "font.size": 10,
        "axes.labelsize": 11,
        "xtick.labelsize": 9,
        "ytick.labelsize": 9,
        "legend.fontsize": 10,
    })

    fig = plt.figure(figsize=(10.8, 6.8))

    outer = GridSpec(
        2,
        3,
        figure=fig,
        left=0.075,
        right=0.99,
        top=0.86,
        bottom=0.22,
        wspace=0.28,
        hspace=1.1,
    )

    legend_handles = None

    for row, metric_type in enumerate(METRIC_TYPES):
        for col, backend in enumerate(BACKENDS):
            panel_label = f"({chr(ord('a') + col)}) {backend} backends"
            handles = plot_panel(
                fig=fig,
                outer_spec=outer[row, col],
                data=load_panel_data(data_dir, backend, metric_type),
                panel_label=panel_label,
            )
            if legend_handles is None:
                legend_handles = handles

    fig.text(
        0.018,
        0.75,
        "percentile",
        va="center",
        rotation="vertical",
        fontsize=12,
    )
    fig.text(
        0.018,
        0.305,
        "percentile",
        va="center",
        rotation="vertical",
        fontsize=12,
    )

    fig.text(
        0.5,
        0.51,
        "Monitoring latency for kernel metrics",
        ha="center",
        va="center",
        fontsize=12,
        fontweight="bold",
    )

    fig.text(
        0.5,
        0.085,
        "Monitoring latency for user metrics",
        ha="center",
        va="center",
        fontsize=12,
        fontweight="bold",
    )

    fig.legend(
        legend_handles,
        [label for _, label, _, _ in SERIES],
        loc="upper center",
        bbox_to_anchor=(0.5, 0.985),
        ncol=4,
        frameon=False,
        handlelength=2.0,
        columnspacing=1.5,
    )

    return fig


def main():
    parser = argparse.ArgumentParser(description="Plot monitoring latency")
    parser.add_argument("--claim", type=int, choices=(1, 2))
    args = parser.parse_args()
    data_dir = ROOT / "data" / (f"claim{args.claim}" if args.claim else "fig10")
    out = ROOT / "figures/out"
    if args.claim:
        out /= f"claim{args.claim}"
    if args.claim == 1:
        fig = plot_claim1(data_dir / "monitoring-latency")
        out_pdf = out / "fig4.pdf"
    else:
        fig = plot_full(data_dir)
        out_pdf = out / ("monitoring-latency.pdf" if args.claim else "fig10.pdf")
    out.mkdir(parents=True, exist_ok=True)
    fig.savefig(out_pdf, bbox_inches="tight", pad_inches=0.05)

    plt.close(fig)
    print(f"[OK] saved: {out_pdf}")


if __name__ == "__main__":
    main()
