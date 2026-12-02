from __future__ import annotations

import math


def clamp(value: float, low: float | None, high: float | None) -> float:
    if high is not None and value > high:
        value = high
    if low is not None and value < low:
        value = low
    return value


def snap(
    value: float, low: float | None, high: float | None, step: float | None
) -> float:
    if not step or step <= 0:
        return clamp(value, low, high)
    value = math.floor(value / step + 0.5) * step
    if high is not None and value > high:
        value = math.floor(high / step + 1e-9) * step
    if low is not None and value < low:
        value = math.ceil(low / step - 1e-9) * step
    return round(value, 6)
