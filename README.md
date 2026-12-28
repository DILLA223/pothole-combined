# Pothole Watch + Sensor (Python server)

One page on the phone does two jobs at once:
- the **camera** looks for potholes (your trained model, running in the phone browser) and warns the driver;
- the **motion sensor and GPS** stream to this Python server, which detects the bump when you actually drive over one.

Python then matches the two:

| Result | Meaning |
|---|---|
| **confirmed** | the camera saw a pothole and the car hit it within a few seconds (most reliable) |
| **felt** | a bump with no camera sighting (missed by the camera, or not in view) |
| **seen** | the camera saw it for a while but the car never hit it (avoided, or possibly a false alarm) |

Everything is stored in `potholes.db` (SQLite) and pushed live to every open page. "Confirmed" entries are also good examples for retraining the model.

## Run
```
pip install -r requirements.txt
python test_logic.py        # optional: checks detection and matching
python server.py
```
Phones only allow the camera and motion sensors over **HTTPS**:
1. **Tunnel (easiest):** `cloudflared tunnel --url http://localhost:8000`, then open the https link on your phone.
2. **Self-signed certificate on your Wi-Fi:**
   ```
   openssl req -x509 -newkey rsa:2048 -nodes -keyout key.pem -out cert.pem -days 365 -subj "/CN=localhost"
   python server.py --cert cert.pem --key key.pem
   ```
   Open `https://YOUR-COMPUTER-IP:8000` and accept the browser warning.

On the phone select **Start driving** and allow camera, motion and location. Open the same address on a laptop to watch live. If the server is unreachable, the camera part keeps working on its own.

No phone? Run `python simulate_phone.py` while the server is running.

## Your own model
`static/best.onnx` and `static/config.json` are the current model. After training with `pothole_watch_training.ipynb`, replace both files with the new `model.onnx` and `config.json` (the config names the model file).

## Data
`/api/potholes`, `/api/potholes.csv`, `/api/potholes.geojson` (open the GeoJSON at geojson.io to see a map).

## Security
Anyone who can reach the server can read the data and send readings. Before exposing it online:
```
ACCESS_TOKEN=pick-a-long-secret python server.py
```
and open the page as `https://your-link/?token=pick-a-long-secret`. Pothole locations show where a driver has been, so treat the data as personal.
Safety: mount the phone, never touch it while driving. This is a warning aid and can miss potholes or flag things that are not potholes.
