"""Run:  python test_logic.py"""
import math, random
from detector import Detector, severity
from fusion import Fuser

def drive(moving=True, spike=True, seconds=12):
    d, events = Detector(), []
    random.seed(2)
    gx, gy, gz = 3.0, 4.0, 8.5
    gm = math.sqrt(gx*gx + gy*gy + gz*gz)
    for i in range(60 * seconds):
        up = random.uniform(-.3, .3)
        if spike and 360 <= i < 364:
            up += 9 if i % 2 == 0 else -9
        _, ev = d.feed(i * 1000 / 60, gx + up*gx/gm, gy + up*gy/gm, gz + up*gz/gm, moving)
        if ev: events.append(ev)
    return d, events

# --- detector ---
assert drive(spike=False)[1] == [];                       print("smooth road: no false alarm")
ev = drive()[1];  assert len(ev) == 1;                    print("pothole detected:", ev[0])
assert drive(moving=False)[1] == [];                      print("stopped: ignored")
assert severity(3.5) == "Low" and severity(7) == "Moderate" and severity(12) == "High"

# --- fusion ---
f = Fuser(); f.add_camera(4200, .7, "close", "Low"); f.add_camera(4700, .8, "close", "Moderate")
s = f.match_bump(6000);  assert s and s.conf == .8 and s.sev == "Moderate";  print("seen then hit -> confirmed")
f.add_camera(6600, .8, "close", "Low")                  # still in view just after the hit: absorbed
assert f.flush(20000) == [];                              print("no duplicate 'seen' after a confirmed hit")
f = Fuser();  assert f.match_bump(6000) is None;          print("bump with no sighting -> felt")
f = Fuser(); f.add_camera(1000, .6, "mid", "Low"); f.add_camera(1500, .7, "close", "Low")
assert f.flush(3000) == [] and len(f.flush(7000)) == 1;   print("persistent sighting, no bump -> seen")
f = Fuser(); f.add_camera(1000, .55, "mid", "Low")
assert f.flush(9000) == [];                               print("single flicker ignored")
f = Fuser(); f.add_camera(1000, .7, "close", "Low")
assert f.match_bump(9000) is None;                        print("sighting too old to match a bump")
print("all tests passed")
