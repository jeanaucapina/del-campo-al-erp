"""sim_nodo.py · simulador del nodo LoRaWAN TR-01 y de ChirpStack (modo demo, sin hardware).

Sustituye a la cadena  nodo Heltec ─► gateway ─► ChirpStack  publicando en MQTT exactamente lo que publica la
integración MQTT de ChirpStack v4 (JSON):

    application/<app>/device/<devEui>/event/up       cada PERIODO s (trama de 10 bytes, fPort 2, ya decodificada en "object")
    application/<app>/device/<devEui>/command/down   ◄─ lo escucha: bajada de proceso (fPort 10, 3 bytes) de proceso_tanque.py

La trama y el objeto decodificado son los mismos que genera el firmware firmware/Nodo_Tanque_V3 y el codec
chirpstack/decoder_chirpstack.js, así que Node-RED, el gemelo y Odoo no notan la diferencia.

Para provocar la alarma R2 de temperatura desde la demo:
    mosquitto_pub -t demo/tanque/temperatura -m 35      (fuera de [5, 30] °C → alarma_temp)
    mosquitto_pub -t demo/tanque/temperatura -m auto    (vuelve a la temperatura simulada)

Variables de entorno: MQTT_HOST (tab-broker), MQTT_PORT (1883), PERIODO (5 s), APP_ID, DEV_EUI, NIVEL_INICIAL (55).
"""
import base64, datetime, json, math, os, random, struct, time, uuid
import paho.mqtt.client as mqtt

HOST = os.environ.get("MQTT_HOST", "tab-broker")
PORT = int(os.environ.get("MQTT_PORT", "1883"))
PERIODO = float(os.environ.get("PERIODO", "5"))
APP = os.environ.get("APP_ID", "00000000-0000-0000-0000-000000000000")
EUI = os.environ.get("DEV_EUI", "0011223344556677").lower()
GW = os.environ.get("GATEWAY_ID", "0016c001ff000000")
CANALES = [902.3 + 0.2 * i for i in range(8)]          # US915 sub-banda 1 (canales 0-7)

E = {"nivel": float(os.environ.get("NIVEL_INICIAL", "55")), "temp_fija": None, "bajada": None, "fcnt": 0,
     "t0": time.time(), "dev_addr": "%08x" % random.getrandbits(32)}


def trama(temp_c, nivel):
    """Trama de 10 bytes del firmware: VER|ALM_T|ALM_N, TEMP (décimas), NIV (décimas), TS (s desde el arranque), EXP."""
    t_dc, n_dc = int(round(temp_c * 10)), int(round(nivel * 10))
    alm_t = 1 if (t_dc < 50 or t_dc > 300) else 0        # fuera de [5, 30] °C
    alm_n = 1 if (n_dc < 200 or n_dc > 900) else 0       # fuera de [20, 90] %
    ts = int(time.time() - E["t0"])
    return struct.pack(">BhHIB", (1 << 4) | (alm_t << 3) | (alm_n << 2), t_dc, n_dc, ts, 0), alm_t, alm_n, ts


def temperatura():
    if E["temp_fija"] is not None:
        return E["temp_fija"]
    t = time.time()
    return round(21 + 2.5 * math.sin(t / 300) + random.uniform(-0.2, 0.2), 1)   # 18,5 – 23,5 °C


def subir(c):
    if E["bajada"] is not None:                          # clase A: la bajada llegó en la ventana del envío anterior
        E["nivel"] = E["bajada"]; E["bajada"] = None
    temp = temperatura()
    datos, alm_t, alm_n, ts = trama(temp, E["nivel"])
    E["fcnt"] += 1
    ahora = datetime.datetime.now(datetime.timezone.utc)
    sf = 7 + random.choice([0, 0, 0, 1])
    ev = {
        "deduplicationId": str(uuid.uuid4()),
        "time": ahora.isoformat(),
        "deviceInfo": {"tenantName": "Demo", "applicationId": APP, "applicationName": "planta-demo",
                       "deviceProfileName": "us915-fsb1", "deviceName": "TR-01", "devEui": EUI},
        "devAddr": E["dev_addr"], "adr": True, "dr": 10 - sf, "fCnt": E["fcnt"], "fPort": 2, "confirmed": True,
        "data": base64.b64encode(datos).decode(),
        "object": {"temperatura": temp, "nivel": round(E["nivel"], 1), "alarma_temp": bool(alm_t),
                   "alarma_nivel": bool(alm_n), "ts_s": ts, "ts_nodo": ts, "ts_iso": ahora.isoformat(), "experimento": 0},
        "rxInfo": [{"gatewayId": GW, "uplinkId": random.getrandbits(31), "rssi": random.randint(-75, -45),
                    "snr": round(random.uniform(6, 11), 1), "channel": random.randrange(8), "context": "",
                    "metadata": {"region_config_id": "us915_0"}}],
        "txInfo": {"frequency": int(random.choice(CANALES) * 1e6),
                   "modulation": {"lora": {"bandwidth": 125000, "spreadingFactor": sf, "codeRate": "CR_4_5"}}},
    }
    c.publish(f"application/{APP}/device/{EUI}/event/up", json.dumps(ev))
    print(time.strftime("%H:%M:%S"), f"up fCnt {E['fcnt']}: nivel {E['nivel']:.1f} %, temp {temp} °C"
          + (" ALARMA" if alm_t or alm_n else ""), flush=True)


def on_connect(c, u, f, rc, *x):
    c.subscribe([(f"application/+/device/{EUI}/command/down", 0), ("demo/tanque/temperatura", 0)])
    c.publish(f"application/{APP}/device/{EUI}/event/join", json.dumps(
        {"deviceInfo": {"deviceName": "TR-01", "devEui": EUI, "applicationId": APP}, "devAddr": E["dev_addr"],
         "time": datetime.datetime.now(datetime.timezone.utc).isoformat()}))
    print("conectado a", HOST, "· nodo simulado", EUI, flush=True)


def on_message(c, u, msg):
    if msg.topic == "demo/tanque/temperatura":
        v = msg.payload.decode(errors="replace").strip()
        try:
            E["temp_fija"] = None if v.lower() == "auto" else float(v)
        except ValueError:
            return
        print("temperatura forzada:", E["temp_fija"], flush=True)
        return
    try:
        d = json.loads(msg.payload)
        b = base64.b64decode(d.get("data", ""))
    except Exception:
        return
    if d.get("fPort") == 10 and len(b) == 3:             # bajada de proceso: nivel (décimas, big-endian) + banderas
        n, flags = struct.unpack(">HB", b)
        E["bajada"] = min(1000, n) / 10.0
        print(f"bajada: nivel {E['bajada']:.1f} % (válvula {flags & 1}, bomba {(flags >> 1) & 1})", flush=True)


try:
    c = mqtt.Client(mqtt.CallbackAPIVersion.VERSION1)
except AttributeError:
    c = mqtt.Client()
c.on_connect, c.on_message = on_connect, on_message
while True:
    try:
        c.connect(HOST, PORT, 30); break
    except OSError:
        print("esperando al broker", HOST, flush=True); time.sleep(3)
c.loop_start()
time.sleep(2)
while True:
    subir(c)
    time.sleep(PERIODO)
