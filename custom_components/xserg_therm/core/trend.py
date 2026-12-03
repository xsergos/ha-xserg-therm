from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime, timedelta

SAMPLE_SPACING = timedelta(seconds=50)
MIN_SAMPLES = 3
MIN_SPAN_SHARE = 3

type History = Mapping[str, tuple[tuple[datetime, float], ...]]


def update_history(
    history: History,
    temperatures: Mapping[str, float | None],
    now: datetime,
    window: timedelta,
) -> dict[str, tuple[tuple[datetime, float], ...]]:
    updated: dict[str, tuple[tuple[datetime, float], ...]] = {}
    for room_id in temperatures:
        samples = [
            sample
            for sample in history.get(room_id, ())
            if timedelta(0) <= now - sample[0] <= window
        ]
        value = temperatures[room_id]
        if value is not None and (
            not samples or now - samples[-1][0] >= SAMPLE_SPACING
        ):
            samples.append((now, value))
        updated[room_id] = tuple(samples)
    return updated


def slope(
    samples: tuple[tuple[datetime, float], ...], window: timedelta
) -> float | None:
    if len(samples) < MIN_SAMPLES:
        return None
    start = samples[0][0]
    hours = [(moment - start).total_seconds() / 3600 for moment, _ in samples]
    if hours[-1] * 3600 < window.total_seconds() / MIN_SPAN_SHARE:
        return None
    values = [value for _, value in samples]
    mean_x = sum(hours) / len(hours)
    mean_y = sum(values) / len(values)
    spread = sum((x - mean_x) ** 2 for x in hours)
    if spread <= 0:
        return None
    return (
        sum((x - mean_x) * (y - mean_y) for x, y in zip(hours, values, strict=True))
        / spread
    )
