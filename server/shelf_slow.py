"""Per-transfer speed indication. The caller owns the clock and all download decisions."""

from collections import deque
from math import isfinite

LIMIT = 5_000_000  # Decimal bytes per second
HOLD = 30
WINDOW = 5
MAX_GAP = 6


class SlowSpeed:
    """Use one instance per active file and create a fresh one for each source attempt."""

    def __init__(self):
        self._points = deque()
        self._total = 0
        self._since = None
        self._average = 0

    def _reset(self):
        self._points.clear()
        self._total = 0
        self._since = None
        self._average = 0

    def _reading(self, now):
        seconds = 0 if self._since is None else int(now - self._since)
        return {"slow": seconds >= HOLD, "seconds": seconds, "average": self._average}

    def tick(self, done, total, rate, now):
        """Observe an incomplete transfer. Inputs are bytes, bytes/s and monotonic seconds."""
        if not 0 < done < total or not isfinite(now) or not isfinite(rate) or rate < 0:
            self._reset()
            return self._reading(now)

        points = self._points
        if points:
            last, previous = points[-1]
            if total != self._total or done < previous or not 0 <= now - last <= MAX_GAP:
                self._reset()
            elif now == last:
                # A repeated callback cannot contribute another interval.
                return self._reading(now)

        if not points:
            # The initial byte count can include a resumed file or preallocated space.
            # Wait for evidence of network activity and never count these bytes as new.
            if not rate:
                return self._reading(now)
            self._total = total
            self._average = round(rate)
            points.append((now, done))
        else:
            points.append((now, done))
            cutoff = now - WINDOW
            while points[1][0] <= cutoff:
                points.popleft()
            start, base = points[0]
            if start < cutoff:
                # Interpolate just the boundary interval for irregularly spaced polls.
                end, value = points[1]
                base += (value - base) * (cutoff - start) / (end - start)
                start = cutoff
            self._average = round((done - base) / (now - start))

        if self._average >= LIMIT:
            self._since = None
        elif self._since is None:
            self._since = now
        return self._reading(now)
