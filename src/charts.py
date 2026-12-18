"""Progress charts rendered to PNG bytes (no GUI backend needed)."""

from __future__ import annotations

import io

from stats import DayStat


def render_progress_chart(
    title: str,
    stats: list[DayStat],
    *,
    ylabel: str,
    invert: bool = False,
) -> bytes:
    """Headline metric per session on top, average feeling below."""
    # Imported lazily: the bot only pays for matplotlib when a chart is requested.
    from matplotlib.dates import AutoDateLocator, ConciseDateFormatter
    from matplotlib.figure import Figure

    points = [item for item in stats if item.value is not None]
    figure = Figure(figsize=(8, 6), dpi=110)
    top, bottom = figure.subplots(2, 1, sharex=True, gridspec_kw={'height_ratios': [3, 1.3]})

    days = [item.day for item in points]
    top.plot(days, [item.value for item in points], marker='o', color='#2a6df4')
    top.set_title(title)
    top.set_ylabel(ylabel)
    top.grid(True, alpha=0.3)
    if invert:
        top.invert_yaxis()

    feelings = [(item.day, item.avg_feeling) for item in points if item.avg_feeling is not None]
    if feelings:
        bottom.plot([day for day, _ in feelings], [value for _, value in feelings],
                    marker='o', markersize=4, linewidth=1, color='#4c9f38')
    bottom.set_ylim(0.5, 5.5)
    bottom.set_ylabel('Оценка')
    bottom.grid(True, axis='y', alpha=0.3)

    locator = AutoDateLocator()
    bottom.xaxis.set_major_locator(locator)
    bottom.xaxis.set_major_formatter(ConciseDateFormatter(locator))

    figure.tight_layout()
    buffer = io.BytesIO()
    figure.savefig(buffer, format='png')
    return buffer.getvalue()
