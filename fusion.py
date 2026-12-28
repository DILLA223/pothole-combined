"""Match what the camera saw with what the car felt.
A pothole seen by the camera and then hit within a few seconds is 'confirmed'.
A bump with no sighting is 'felt'. A persistent sighting with no bump is 'seen'."""

RANK = {"Low": 0, "Moderate": 1, "High": 2}


class Sighting:
    def __init__(self, t, conf, zone, sev, lat, lon, kmh):
        self.first_t = self.last_t = t
        self.conf, self.zone, self.sev = conf, zone, sev
        self.lat, self.lon, self.kmh = lat, lon, kmh
        self.hits = 1
        self.matched = False
        self.bump_t = None


class Fuser:
    def __init__(self, before_ms=4000, after_ms=500, expire_ms=5000, merge_ms=1500, absorb_ms=2500):
        self.before_ms, self.after_ms, self.expire_ms, self.merge_ms, self.absorb_ms = before_ms, after_ms, expire_ms, merge_ms, absorb_ms
        self.items = []

    def add_camera(self, t, conf, zone, sev, lat=None, lon=None, kmh=None):
        if self.items and self.items[-1].matched and t <= self.items[-1].bump_t + self.absorb_ms:
            s = self.items[-1]                                              # the pothole we just drove over
            s.last_t = max(s.last_t, t)
            return s
        if self.items and t - self.items[-1].last_t <= self.merge_ms:      # same pothole, still in view
            s = self.items[-1]
            s.last_t = max(s.last_t, t)
            s.conf = max(s.conf, conf)
            s.hits += 1
            if RANK.get(sev, 0) > RANK.get(s.sev, 0):
                s.sev = sev
            return s
        s = Sighting(t, conf, zone, sev, lat, lon, kmh)
        self.items.append(s)
        return s

    def match_bump(self, t):
        best = None
        for s in self.items:
            if s.matched:
                continue
            if s.last_t >= t - self.before_ms and s.first_t <= t + self.after_ms:
                if best is None or s.conf > best.conf:
                    best = s
        if best:
            best.matched = True
            best.bump_t = t
        return best

    def flush(self, now):
        """Return sightings that were never followed by a bump and are old enough to log as 'seen'."""
        seen, keep = [], []
        for s in self.items:
            if now - s.last_t <= self.expire_ms:
                keep.append(s)
            elif not s.matched and s.conf >= 0.5 and (s.hits >= 2 or s.conf >= 0.8):
                seen.append(s)
        self.items = keep
        return seen
