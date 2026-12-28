"""Progress charts rendered to PNG bytes (no GUI backend needed).

Design rules shared by every chart:
* X is the session number, labelled with the date (``дд.мм``), so a long break does
  not squash the sessions around it; the line is cut across breaks longer than
  ``GAP_DAYS``.
* Every set is a dot (slightly spread sideways); its colour is the feeling 1–5.
  The line goes through the best set of each session.
* Exact values are written above the points and used as axis ticks.
"""

from __future__ import annotations

import io
from datetime import date

from bot_choices import fmt_num
from duration import format_clock
from stats import MODE_ASSISTED, MODE_BODYWEIGHT, DayStat, has_load_data, has_weight_data

GAP_DAYS = 21
FEELING_CMAP = 'RdYlGn'
LINE_COLOR = '#2a4d8f'
NO_FEELING_COLOR = '#9a9a9a'
MAX_LABELS = 30


def _figure(width: float, height: float):
    # Imported lazily: the bot only pays for matplotlib when a chart is requested.
    from matplotlib.figure import Figure

    return Figure(figsize=(width, height), dpi=110, layout='constrained')


def _png(figure) -> bytes:
    buffer = io.BytesIO()
    figure.savefig(buffer, format='png')
    return buffer.getvalue()


def _width(count: int) -> float:
    return min(12.0, max(7.5, 5.5 + count * 0.35))


def _segments(stats: list[DayStat]) -> list[list[int]]:
    """Indexes of consecutive sessions, split where the break exceeds ``GAP_DAYS``."""
    segments: list[list[int]] = []
    for index, item in enumerate(stats):
        if segments and (item.day - stats[index - 1].day).days <= GAP_DAYS:
            segments[-1].append(index)
        else:
            segments.append([index])
    return segments


def _date_ticks(stats: list[DayStat]) -> tuple[list[int], list[str]]:
    count = len(stats)
    stride = max(1, -(-count // 14))
    positions = list(range(0, count, stride))
    if positions[-1] != count - 1 and count - 1 - positions[-1] >= max(1, stride // 2):
        positions.append(count - 1)
    labels = []
    previous_year: int | None = None
    for position in positions:
        day: date = stats[position].day
        text = f'{day.day:02d}.{day.month:02d}'
        if previous_year is None or day.year != previous_year:
            text += f'\n{day.year}'
        previous_year = day.year
        labels.append(text)
    return positions, labels


def _spread(index: int, count: int) -> list[float]:
    if count <= 1:
        return [float(index)]
    width = min(0.3, 0.09 * (count - 1))
    return [index - width / 2 + width * step / (count - 1) for step in range(count)]


def _feeling_colors(feelings: list[int | None]):
    from matplotlib import colormaps

    cmap = colormaps[FEELING_CMAP]
    return [cmap((value - 1) / 4) if value is not None else NO_FEELING_COLOR for value in feelings]


def _scatter_sets(ax, stats: list[DayStat], value_of) -> None:
    """A dot per set, coloured by feeling."""
    xs: list[float] = []
    ys: list[float] = []
    feelings: list[int | None] = []
    for index, item in enumerate(stats):
        points = [(point, value_of(point, item)) for point in item.points]
        points = [(point, value) for point, value in points if value is not None]
        for x, (point, value) in zip(_spread(index, len(points)), points):
            xs.append(x)
            ys.append(value)
            feelings.append(point.feeling)
    if xs:
        ax.scatter(xs, ys, c=_feeling_colors(feelings), s=46, edgecolors='#333333',
                   linewidths=0.5, zorder=3)


def _plot_line(ax, stats: list[DayStat], values: list[float | None], *, color=LINE_COLOR,
               label: str | None = None, linestyle='-', marker='o', labels: bool = True,
               label_offset: int = 8) -> None:
    named = False
    for segment in _segments(stats):
        xs = [index for index in segment if values[index] is not None]
        ys = [values[index] for index in xs]
        if not xs:
            continue
        ax.plot(xs, ys, color=color, linewidth=1.6, linestyle=linestyle, marker=marker,
                markersize=4 if marker else 0, zorder=2,
                label=label if not named else None)
        named = True
    if not labels:
        return
    indexes = [index for index, value in enumerate(values) if value is not None]
    if len(indexes) > MAX_LABELS:
        step = -(-len(indexes) // MAX_LABELS)
        keep = set(indexes[::step]) | {indexes[-1]}
        indexes = [index for index in indexes if index in keep]
    for index in indexes:
        ax.annotate(fmt_num(round(values[index], 2)), (index, values[index]),
                    xytext=(0, label_offset), textcoords='offset points',
                    ha='center', va='bottom', fontsize=8, color='#222222', zorder=4)


def _pad(ax, values: list[float], *, invert: bool = False, floor: float | None = None) -> None:
    low, high = min(values), max(values)
    span = high - low
    pad = span * 0.25 if span else max(abs(high) * 0.2, 1.0)
    bottom = low - pad
    if floor is not None:
        bottom = max(floor, bottom)
    ax.set_ylim(bottom, high + pad * 1.4)
    if invert:
        ax.invert_yaxis()


def _tick_values(ax, values: list[float], *, integers: bool = False) -> None:
    """Axis ticks at the real values (2.5 vs 3.75 must be readable)."""
    unique = sorted({round(value, 2) for value in values})
    if len(unique) > 1:
        # Skip a tick that would sit on top of its neighbour (72.5 / 72.2 / 70.5).
        gap = (unique[-1] - unique[0]) * 0.05
        kept = [unique[0]]
        for value in unique[1:]:
            if value - kept[-1] >= gap:
                kept.append(value)
        unique = kept
    if 1 < len(unique) <= 12:
        ax.set_yticks(unique)
        ax.set_yticklabels([fmt_num(value) for value in unique])
    elif integers:
        from matplotlib.ticker import MaxNLocator

        ax.yaxis.set_major_locator(MaxNLocator(integer=True))


def _colorbar(figure, axes) -> None:
    from matplotlib import colormaps
    from matplotlib.cm import ScalarMappable
    from matplotlib.colors import Normalize

    mappable = ScalarMappable(norm=Normalize(1, 5), cmap=colormaps[FEELING_CMAP])
    bar = figure.colorbar(mappable, ax=axes, location='right', shrink=0.85, ticks=[1, 2, 3, 4, 5])
    bar.set_label('самочувствие', fontsize=9)


def _style_axis(ax, ylabel: str) -> None:
    ax.set_ylabel(ylabel)
    ax.grid(True, alpha=0.3)
    ax.set_axisbelow(True)


def _finish_x(figure, axes, stats: list[DayStat]) -> None:
    positions, labels = _date_ticks(stats)
    last = axes[-1]
    last.set_xticks(positions)
    last.set_xticklabels(labels, fontsize=8)
    for ax in axes:
        ax.set_xlim(-0.6, len(stats) - 0.4)
    _colorbar(figure, axes)


def render_strength_chart(title: str, stats: list[DayStat], *, mode: str) -> bytes:
    """Optional load block (assisted lifts with a known body weight), weight block, reps block."""
    show_load = mode == MODE_ASSISTED and has_load_data(stats)
    show_weight = mode != MODE_BODYWEIGHT and has_weight_data(stats)
    count = len(stats)
    rows = int(show_load) + int(show_weight) + 1
    figure = _figure(_width(count), {1: 4.0, 2: 6.6, 3: 9.2}[rows])
    axes = list(figure.subplots(rows, 1, sharex=True, squeeze=False)[:, 0])
    blocks = iter(axes)
    first = axes[0]

    if show_load:
        ax = next(blocks)
        loads = [item.load for item in stats]
        bodies = [item.body for item in stats]
        _plot_line(ax, stats, bodies, color='#8a8a8a', label='вес тела', linestyle='--',
                   marker=None, labels=False)
        _scatter_sets(ax, stats, lambda point, item: (
            item.body - point.weight if item.body is not None and point.weight is not None else None
        ))
        _plot_line(ax, stats, loads, label='нагрузка', label_offset=8)
        known = [value for value in loads + bodies if value is not None]
        _pad(ax, known, floor=0.0)
        _tick_values(ax, [value for value in loads if value is not None])
        _style_axis(ax, 'нагрузка, кг\n(вес тела − помощь)')
        ax.legend(loc='best', fontsize=8)

    if show_weight:
        ax = next(blocks)
        assisted = mode == MODE_ASSISTED
        _scatter_sets(ax, stats, lambda point, item: point.weight)
        best = [item.value for item in stats]
        _plot_line(ax, stats, best)
        everything = [point.weight for item in stats for point in item.points if point.weight is not None]
        _pad(ax, everything, invert=assisted, floor=0.0)
        _tick_values(ax, everything)  # every plotted value, not just the best sets
        _style_axis(ax, 'помощь, кг (меньше — лучше)' if assisted else 'вес, кг')

    reps_ax = axes[-1]
    _scatter_sets(reps_ax, stats, lambda point, item: point.reps)
    best_reps = [float(item.reps) if item.reps is not None else None for item in stats]
    _plot_line(reps_ax, stats, best_reps)
    everything = [point.reps for item in stats for point in item.points if point.reps is not None]
    if everything:
        _pad(reps_ax, everything, floor=0.0)
    _tick_values(reps_ax, everything, integers=True)
    _style_axis(reps_ax, 'повторы лучшего подхода' if rows > 1 else 'повторы (лучший подход)')
    first.set_title(title)

    _finish_x(figure, axes, stats)
    return _png(figure)


def render_overview(weekly: list[tuple[date, int]], body: list[tuple[date, float]]) -> bytes:
    """Workouts per week (bars) and, when there are measurements, the body weight line."""
    rows = 2 if len(body) >= 2 else 1
    figure = _figure(8.5, 3.6 * rows + 0.4)
    axes = list(figure.subplots(rows, 1, squeeze=False)[:, 0])

    bars = axes[0]
    xs = list(range(len(weekly)))
    counts = [count for _week, count in weekly]
    bars.bar(xs, counts, width=0.65, color=['#2a4d8f' if count else '#cfd6e6' for count in counts], zorder=2)
    for x, count in zip(xs, counts):
        if count:
            bars.annotate(str(count), (x, count), xytext=(0, 3), textcoords='offset points',
                          ha='center', fontsize=9)
    average = sum(counts) / len(counts) if counts else 0
    if average:
        bars.axhline(average, color='#c0562b', linestyle='--', linewidth=1.2, zorder=3,
                     label=f'в среднем {average:.1f}')
        bars.legend(loc='upper left', fontsize=8)
    bars.set_xticks(xs)
    bars.set_xticklabels([f'{week.day:02d}.{week.month:02d}' for week, _count in weekly], fontsize=8)
    bars.set_ylim(0, max(counts + [3]) + 1)
    from matplotlib.ticker import MaxNLocator

    bars.yaxis.set_major_locator(MaxNLocator(integer=True))
    _style_axis(bars, 'тренировок в неделю')
    bars.set_title('Посещаемость (неделя с понедельника)')

    if rows == 2:
        line = axes[1]
        days = [day for day, _kg in body]
        values = [kg for _day, kg in body]
        line.plot(days, values, color=LINE_COLOR, marker='o', markersize=4, linewidth=1.6, zorder=2)
        for day, kg in body[-12:]:
            line.annotate(fmt_num(round(kg, 1)), (day, kg), xytext=(0, 7), textcoords='offset points',
                          ha='center', fontsize=8)
        low, high = min(values), max(values)
        pad = max((high - low) * 0.3, 1.0)
        line.set_ylim(low - pad, high + pad * 1.4)
        from matplotlib.dates import DateFormatter

        line.xaxis.set_major_formatter(DateFormatter('%d.%m'))
        line.tick_params(axis='x', labelsize=8)
        _style_axis(line, 'вес тела, кг')
        line.set_title('Вес тела')
    return _png(figure)


def render_cardio_chart(title: str, stats: list[DayStat], *, bike: bool = False) -> bytes:
    """Distance, speed or resistance (average and peak) and time (total and at the peak)."""
    count = len(stats)
    figure = _figure(_width(count), 8.6)
    distance_ax, speed_ax, time_ax = figure.subplots(3, 1, sharex=True)
    axes = [distance_ax, speed_ax, time_ax]
    xs = list(range(count))

    distances = [item.distance for item in stats]
    _plot_line(distance_ax, stats, distances)
    known = [value for value in distances if value is not None]
    if known:
        _pad(distance_ax, known, floor=0.0)
    _style_axis(distance_ax, 'дистанция, км')
    distance_ax.set_title(title)

    average = [item.value for item in stats]
    peak = [item.peak_speed for item in stats]
    _plot_line(speed_ax, stats, peak, color='#c0562b', label='пик', linestyle='--',
               marker='^', labels=True, label_offset=7)
    _plot_line(speed_ax, stats, average, label='средняя', labels=True, label_offset=-17)
    feelings = [item.avg_feeling for item in stats]
    if any(value is not None for value in feelings):
        speed_ax.scatter(xs, [value or 0 for value in average],
                         c=_feeling_colors([round(v) if v is not None else None for v in feelings]),
                         s=55, edgecolors='#333333', linewidths=0.5, zorder=3)
    speeds = [value for value in average + peak if value is not None]
    if speeds:
        _pad(speed_ax, speeds, floor=0.0)
    _style_axis(speed_ax, 'сопротивление' if bike else 'скорость, км/ч')
    speed_ax.legend(loc='best', fontsize=8)

    total = [item.minutes for item in stats]
    at_peak = [(item.peak_seconds or 0) / 60 for item in stats]
    time_ax.bar(xs, total, width=0.6, color='#9db8e8', label='всего', zorder=2)
    time_ax.bar(xs, at_peak, width=0.6, color='#c0562b', alpha=0.85, label='на пике', zorder=3)
    for x, value in zip(xs, total):
        time_ax.annotate(format_clock(value * 60), (x, value), xytext=(0, 3),
                         textcoords='offset points', ha='center', fontsize=8)
    _style_axis(time_ax, 'время, мин')
    time_ax.set_ylim(0, max(total) * 1.18 if total else 1)
    time_ax.legend(loc='upper left', fontsize=8)

    _finish_x(figure, axes, stats)
    return _png(figure)


def render_cardio_profile(
    title: str, latest: DayStat, previous: DayStat | None, *, bike: bool = False
) -> bytes:
    """Speed (or resistance) over time inside one workout: the latest against the previous one."""
    figure = _figure(8.4, 4.6)
    ax = figure.subplots(1, 1)

    def draw(item: DayStat, *, color: str, linestyle: str, width: float, fill: bool, label: str):
        if bike:
            stages = [point for point in item.points if point.time and point.level]
            metric = lambda point: point.level
        else:
            stages = [point for point in item.points if point.time and point.speed]
            metric = lambda point: point.speed
        edges = [0.0]
        for point in stages:
            edges.append(edges[-1] + point.time / 60)
        speeds = [metric(point) for point in stages]
        if not speeds:
            return []
        ax.step(edges, [*speeds, speeds[-1]], where='post', color=color, linestyle=linestyle,
                linewidth=width, label=label, zorder=3)
        if fill:
            ax.fill_between(edges, [*speeds, speeds[-1]], step='post', color=color, alpha=0.12, zorder=1)
        return list(zip(edges, speeds))

    if previous is not None:
        draw(previous, color='#8a8a8a', linestyle='--', width=1.5, fill=False,
             label=previous.day.strftime('%d.%m'))
    stages = draw(latest, color=LINE_COLOR, linestyle='-', width=2.2, fill=True,
                  label=f'{latest.day.strftime("%d.%m")} (последняя)')
    for start, speed in stages:
        ax.annotate(fmt_num(speed), (start, speed), xytext=(4, 5), textcoords='offset points',
                    fontsize=8, color=LINE_COLOR)

    ax.set_title(title)
    ax.set_xlabel('минуты тренировки')
    ax.set_ylabel('сопротивление' if bike else 'скорость, км/ч')
    ax.set_ylim(bottom=0)
    ax.set_xlim(left=0)
    ax.grid(True, alpha=0.3)
    ax.legend(loc='best', fontsize=8)
    return _png(figure)
