"""Mide cuánto tarda un cambio en llegar al broker (lo que ve el tablero) por cada camino.
Camino cableado: P1 del Heltec planta (HTTP) -> Modbus -> opcua-py -> Node-RED -> planta/bombeo/presion.
Camino de radio: nivel del nodo del tanque (puente serie 127.0.0.1:8701) -> LoRaWAN -> ChirpStack -> Node-RED -> planta/lorawan/nivel.
Uso: python medir_latencia.py [repeticiones]   -> escribe evidencias/latencia_caminos.txt
"""
import os, sys, time, threading, urllib.request, statistics, pathlib
import paho.mqtt.client as mqtt

PLC = os.environ.get("PLC_URL", "http://localhost:8700")   # Heltec planta: http://<ip>
PUENTE = "http://127.0.0.1:8701"
N = int(sys.argv[1]) if len(sys.argv) > 1 else 5
ult = {}
ev = threading.Event()

def on_msg(c, u, m):
    try:
        ult[m.topic] = (float(m.payload.decode()), time.time())
    except ValueError:
        pass
    ev.set()

def post(url):
    urllib.request.urlopen(urllib.request.Request(url, method="POST"), timeout=5).read()

def esperar(topic, pred, tmax):
    t0 = time.time()
    while time.time() - t0 < tmax:
        v = ult.get(topic)
        if v and v[1] >= t0 - 0.05 and pred(v[0]):
            return v[1]
        ev.wait(0.05); ev.clear()
    return None

c = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
c.on_message = on_msg
c.connect("localhost", 1883)
c.subscribe([("planta/bombeo/presion", 0), ("planta/lorawan/nivel", 0)])
c.loop_start()
time.sleep(2)

lin = []
def log(s):
    print(s); lin.append(s)

log(time.strftime("%Y-%m-%d %H:%M:%S") + f"  {N} cambios por camino")
cab, rad = [], []
for i in range(N):
    v = 400 if i % 2 == 0 else 600
    t0 = time.time(); post(f"{PLC}/api/p1?v={v}")
    t1 = esperar("planta/bombeo/presion", lambda x: abs(x - v * 10 / 1023) < 0.3 or abs(x - v) < 5, 15)
    d = None if t1 is None else t1 - t0
    log(f"cableado  P1={v}: " + ("sin llegar" if d is None else f"{d:.2f} s")); d and cab.append(d)
    time.sleep(1.5)
for i in range(N):
    v = 40 if i % 2 == 0 else 70
    t0 = time.time(); post(f"{PUENTE}/api/nivel?v={v}")
    t1 = esperar("planta/lorawan/nivel", lambda x: abs(x - v) < 0.6, 40)
    d = None if t1 is None else t1 - t0
    log(f"radio     nivel={v}: " + ("sin llegar" if d is None else f"{d:.2f} s")); d and rad.append(d)
post(f"{PLC}/api/p1?v=300"); post(f"{PUENTE}/api/nivel?v=55"); post(f"{PUENTE}/api/sim?on=0")
for nom, xs in (("cableado", cab), ("radio", rad)):
    if xs:
        log(f"{nom}: n={len(xs)} mediana={statistics.median(xs):.2f} s min={min(xs):.2f} max={max(xs):.2f}")
pathlib.Path(__file__).with_name("evidencias").joinpath("latencia_caminos.txt").write_text("\n".join(lin) + "\n", encoding="utf-8")
