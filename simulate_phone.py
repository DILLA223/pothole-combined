"""Pretend to be a phone on a drive: one pothole seen then hit, one hit unseen, one seen but missed.
Run the server first, then:  python simulate_phone.py [ws://localhost:8000]"""
import asyncio, json, math, random, sys
import websockets

async def main(base="ws://localhost:8000"):
    gx, gy, gz = 3.0, 4.0, 8.5
    gm = math.sqrt(gx*gx + gy*gy + gz*gz)
    random.seed(1)
    bumps = (360, 660)                               # 6 s and 11 s
    cams = [(4300, .7, "mid", "Low"), (4800, .8, "close", "Moderate"), (5300, .85, "close", "Moderate"),   # seen, then hit at 6 s
            (14000, .7, "mid", "Low"), (14500, .75, "close", "Low"), (15000, .8, "close", "Low")]          # seen, never hit
    async with websockets.connect(f"{base}/ws/sensor?device=sim") as ws:
        await ws.send(json.dumps({"type": "cfg", "test": False, "sens": 3.5}))
        batch, t = [], 0.0
        for i in range(60 * 22):
            up = random.uniform(-.3, .3)
            if any(b <= i < b + 4 for b in bumps):
                up += 9 if i % 2 == 0 else -9
            batch.append([round(t, 1), gx + up*gx/gm, gy + up*gy/gm, gz + up*gz/gm])
            t += 1000 / 60
            if len(batch) == 12:
                send = [list(c) for c in cams if c[0] <= t]
                cams = [c for c in cams if c[0] > t]
                await ws.send(json.dumps({"type": "batch", "s": batch, "cam": send,
                                          "gps": {"lat": -1.2921, "lon": 36.8219, "speed": 10.0, "acc": 5}}))
                batch = []
                await asyncio.sleep(0.01)

asyncio.run(main(*sys.argv[1:]))
