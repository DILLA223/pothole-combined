"""Pothole Watch + Sensor server (Python).
Serves the camera page, receives each phone's motion/GPS/camera sightings over WebSockets, detects
bumps, matches them with camera sightings, stores everything in SQLite and broadcasts it live."""
import argparse, csv, hmac, io, json, math, os, sqlite3, time
from datetime import datetime
from pathlib import Path

from fastapi import FastAPI, WebSocket, WebSocketDisconnect, HTTPException
from fastapi.responses import JSONResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles

from detector import Detector
from fusion import Fuser

BASE = Path(__file__).parent
DB_PATH = os.environ.get("POTHOLE_DB", str(BASE / "potholes.db"))
TOKEN = os.environ.get("ACCESS_TOKEN", "")      # optional shared secret

app = FastAPI(title="Pothole Watch")
db = sqlite3.connect(DB_PATH, check_same_thread=False)
db.execute("""CREATE TABLE IF NOT EXISTS potholes(
    id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT, device TEXT, lat REAL, lon REAL,
    speed_kmh REAL, peak REAL, severity TEXT, source TEXT, cam_conf REAL)""")
for col, typ in (("source", "TEXT"), ("cam_conf", "REAL")):      # upgrade an older database
    try:
        db.execute(f"ALTER TABLE potholes ADD COLUMN {col} {typ}")
    except sqlite3.OperationalError:
        pass
db.commit()
live_clients = set()
COLS = "id,ts,device,lat,lon,speed_kmh,peak,severity,source,cam_conf"


def authorized(token):
    return not TOKEN or hmac.compare_digest(token or "", TOKEN)


def haversine(a, b):
    r = math.radians
    h = math.sin(r(b[0] - a[0]) / 2) ** 2 + math.cos(r(a[0])) * math.cos(r(b[0])) * math.sin(r(b[1] - a[1]) / 2) ** 2
    return 12742000 * math.asin(math.sqrt(h))


async def broadcast(msg):
    text = json.dumps(msg)
    for ws in list(live_clients):
        try:
            await ws.send_text(text)
        except Exception:
            live_clients.discard(ws)


def recent(limit=100):
    cur = db.execute(f"SELECT {COLS} FROM potholes ORDER BY id DESC LIMIT ?", (limit,))
    keys = COLS.split(",")
    return [dict(zip(keys, r)) for r in cur.fetchall()]


class Device:
    def __init__(self, name):
        self.name = name
        self.det = Detector()
        self.fuser = Fuser()
        self.gps = None
        self.test = False
        self.dist = 0.0
        self.last_pt = None
        self.counts = {"confirmed": 0, "felt": 0, "seen": 0}
        self.last_t = 0.0
        self.last_stats = 0.0

    def moving(self):
        if self.test:
            return True
        return bool(self.gps and self.gps.get("speed") is not None and self.gps["speed"] >= 3)

    def kmh(self):
        sp = self.gps.get("speed") if self.gps else None
        return round(sp * 3.6) if sp is not None else None

    def update_gps(self, g):
        self.gps = g
        if g.get("acc") is not None and g["acc"] > 40:
            return
        pt = (g["lat"], g["lon"])
        if self.last_pt is None:
            self.last_pt = pt
        elif haversine(self.last_pt, pt) >= 4:
            self.dist += haversine(self.last_pt, pt)
            self.last_pt = pt

    def stats(self):
        return {"type": "stats", "device": self.name, "speed_kmh": self.kmh(), "accel": round(abs(self.det.v), 1),
                "peak10": round(self.det.peak10(), 1), "hz": round(self.det.hz), "dist_km": round(self.dist / 1000, 2),
                "counts": self.counts, "rough": self.det.rough, "moving": self.moving(), "thr": round(self.det.thr, 1)}


async def record(dev, source, severity, peak=None, cam_conf=None, lat=None, lon=None, kmh=None):
    ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    cur = db.execute("INSERT INTO potholes(ts,device,lat,lon,speed_kmh,peak,severity,source,cam_conf) VALUES(?,?,?,?,?,?,?,?,?)",
                     (ts, dev.name, lat, lon, kmh, peak, severity, source, cam_conf))
    db.commit()
    dev.counts[source] += 1
    await broadcast({"type": "event", "id": cur.lastrowid, "ts": ts, "device": dev.name, "lat": lat, "lon": lon,
                     "speed_kmh": kmh, "peak": peak, "severity": severity, "source": source, "cam_conf": cam_conf})


@app.websocket("/ws/sensor")
async def ws_sensor(ws: WebSocket, device: str = "phone", token: str = ""):
    if not authorized(token):
        await ws.close(code=4401)
        return
    await ws.accept()
    dev = Device(device[:24])
    try:
        while True:
            msg = json.loads(await ws.receive_text())
            if msg.get("type") == "cfg":
                dev.test = bool(msg.get("test"))
                dev.det.tmin = min(10.0, max(1.5, float(msg.get("sens", 3.5))))
                continue
            if msg.get("type") != "batch":
                continue
            g = msg.get("gps")
            if g and g.get("lat") is not None and g.get("lon") is not None:
                dev.update_gps(g)
            lat = dev.gps["lat"] if dev.gps else None
            lon = dev.gps["lon"] if dev.gps else None
            for t, conf, zone, sev in msg.get("cam", [])[:100]:          # what the camera saw
                dev.last_t = max(dev.last_t, t)
                dev.fuser.add_camera(t, conf, zone, sev, lat, lon, dev.kmh())
            vs = []
            for t, ax, ay, az in msg.get("s", [])[:2000]:                 # what the car felt
                dev.last_t = max(dev.last_t, t)
                v, ev = dev.det.feed(t, ax, ay, az, dev.moving())
                vs.append(round(v, 2))
                if ev:
                    s = dev.fuser.match_bump(ev["t"])
                    await record(dev, "confirmed" if s else "felt", ev["severity"], peak=ev["peak"],
                                 cam_conf=round(s.conf, 2) if s else None, lat=lat, lon=lon, kmh=dev.kmh())
            for s in dev.fuser.flush(dev.last_t):                         # seen but never hit
                await record(dev, "seen", s.sev, cam_conf=round(s.conf, 2), lat=s.lat, lon=s.lon, kmh=s.kmh)
            if vs:
                await broadcast({"type": "samples", "device": dev.name, "v": vs, "thr": round(dev.det.thr, 1)})
            now = time.time()
            if now - dev.last_stats >= 1.0:
                dev.last_stats = now
                await broadcast(dev.stats())
    except WebSocketDisconnect:
        pass
    except Exception as e:                       # bad data from a client must not crash the server
        try:
            await ws.close(code=1003, reason=str(e)[:100])
        except Exception:
            pass


@app.websocket("/ws/live")
async def ws_live(ws: WebSocket, token: str = ""):
    if not authorized(token):
        await ws.close(code=4401)
        return
    await ws.accept()
    live_clients.add(ws)
    await ws.send_text(json.dumps({"type": "log", "items": recent(50)}))
    try:
        while True:
            await ws.receive_text()
    except WebSocketDisconnect:
        pass
    finally:
        live_clients.discard(ws)


def check(token):
    if not authorized(token):
        raise HTTPException(401, "Missing or wrong token")


@app.get("/api/potholes")
def api_potholes(limit: int = 100, token: str = ""):
    check(token)
    return recent(min(max(limit, 1), 1000))


@app.get("/api/potholes.csv")
def api_csv(token: str = ""):
    check(token)
    out = io.StringIO()
    w = csv.writer(out)
    w.writerow(["id", "time", "device", "latitude", "longitude", "speed_kmh", "peak_ms2", "severity", "source", "camera_conf"])
    for r in reversed(recent(1000)):
        w.writerow([r["id"], r["ts"], r["device"], r["lat"], r["lon"], r["speed_kmh"], r["peak"], r["severity"], r["source"], r["cam_conf"]])
    return PlainTextResponse(out.getvalue(), media_type="text/csv",
                             headers={"Content-Disposition": "attachment; filename=potholes.csv"})


@app.get("/api/potholes.geojson")
def api_geojson(token: str = ""):
    check(token)
    feats = [{"type": "Feature", "geometry": {"type": "Point", "coordinates": [r["lon"], r["lat"]]},
              "properties": {k: r[k] for k in ("id", "ts", "device", "speed_kmh", "peak", "severity", "source", "cam_conf")}}
             for r in recent(1000) if r["lat"] is not None]
    return JSONResponse({"type": "FeatureCollection", "features": feats})


# The camera page, model and config are served from static/ (must be mounted last).
app.mount("/", StaticFiles(directory=BASE / "static", html=True), name="static")

if __name__ == "__main__":
    import uvicorn
    p = argparse.ArgumentParser()
    p.add_argument("--host", default="0.0.0.0")
    p.add_argument("--port", type=int, default=8000)
    p.add_argument("--cert", help="TLS certificate (phones need HTTPS for camera and sensors)")
    p.add_argument("--key", help="TLS private key")
    a = p.parse_args()
    uvicorn.run(app, host=a.host, port=a.port, ssl_certfile=a.cert, ssl_keyfile=a.key)
