"""Pothole detection from a phone's accelerometer (pure Python, no dependencies)."""
import math
from collections import deque

LOW_MAX = 6.0      # m/s^2: bumps below this are rated Low
MODERATE_MAX = 10.0  # below this Moderate, above High


def severity(peak: float) -> str:
    return "Low" if peak < LOW_MAX else "Moderate" if peak < MODERATE_MAX else "High"


class Detector:
    """Feed it accelerometer samples (including gravity). It returns the vertical shake
    and, when a bump is detected, an event dict {t, peak, severity}."""

    def __init__(self, tmin=3.5, warmup_ms=2000, refractory_ms=1500, window_ms=300):
        self.tmin = tmin
        self.warmup_ms, self.refractory_ms, self.window_ms = warmup_ms, refractory_ms, window_ms
        self.g = None                 # slow estimate of gravity
        self.e2 = 0.0                 # running energy of the shake (road roughness)
        self.thr = tmin
        self.v = 0.0
        self.pending = None
        self.last_evt = -1e18
        self.t0 = None
        self.last_t = None
        self.hz = 0.0
        self.recent = deque()         # (t, |v|) for the last 10 seconds
        self.rough = {"s": 0, "f": 0, "r": 0}   # seconds on smooth / fair / rough road
        self._next_tick = None

    def feed(self, t, ax, ay, az, moving):
        if self.t0 is None:
            self.t0 = t
        if self.last_t is not None and t > self.last_t:
            inst = 1000.0 / (t - self.last_t)
            self.hz = inst if not self.hz else self.hz * 0.95 + inst * 0.05
        self.last_t = t

        if self.g is None:
            self.g = [ax, ay, az]
        k = 0.02
        self.g = [gi + k * (ai - gi) for gi, ai in zip(self.g, (ax, ay, az))]
        gm = math.sqrt(sum(c * c for c in self.g)) or 9.8
        v = ((ax - self.g[0]) * self.g[0] + (ay - self.g[1]) * self.g[1] + (az - self.g[2]) * self.g[2]) / gm
        self.v = v

        self.recent.append((t, abs(v)))
        while self.recent and t - self.recent[0][0] > 10000:
            self.recent.popleft()

        self.e2 = self.e2 * 0.995 + v * v * 0.005
        self.thr = max(self.tmin, 4 * math.sqrt(self.e2))

        if self._next_tick is None:
            self._next_tick = t + 1000
        while t >= self._next_tick:           # one roughness bucket per second of data
            if moving:
                r = math.sqrt(self.e2)
                self.rough["s" if r < 1.0 else "f" if r < 2.2 else "r"] += 1
            self._next_tick += 1000

        if t - self.t0 < self.warmup_ms:
            return v, None
        if self.pending:
            self.pending["peak"] = max(self.pending["peak"], abs(v))
            if t - self.pending["t"] > self.window_ms:
                p, self.pending = self.pending, None
                return v, {"t": p["t"], "peak": round(p["peak"], 1), "severity": severity(p["peak"])}
        elif abs(v) > self.thr and t - self.last_evt > self.refractory_ms and moving:
            self.pending = {"t": t, "peak": abs(v)}
            self.last_evt = t
        return v, None

    def peak10(self):
        return max((a for _, a in self.recent), default=0.0)
