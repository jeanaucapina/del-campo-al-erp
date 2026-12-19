"""Monitor del gateway LoRaWAN para la pantalla web (gemelo3d/gateway.html).

El gateway-bridge publica en tab-broker los paquetes del gateway en protobuf
(us915_0/gateway/<id>/event/up|stats). El navegador no los lee, asi que este programa los
decodifica con chirpstack-api y los republica en JSON, SIN tocar la configuracion de F3:

  planta/gateway/up      un objeto por paquete oido (frecuencia, canal, SF, RSSI, SNR, tipo, DevAddr,
                         si es de NUESTRO nodo o ajeno, tiempo en el aire calculado)
  planta/gateway/stats   estadisticas cada 30 s del gateway (retenido)
  planta/gateway/info    datos fijos del gateway y contadores acumulados (retenido)

El gateway solo OYE y REENVIA: no sabe de quien es cada paquete. "nuestro" lo decide este
monitor comparando con la DevAddr que ChirpStack asigno a nuestro nodo (de los eventos de aplicacion).

Uso: python monitor_gateway.py [host_broker]
"""
import json, math, os, sys, time
import paho.mqtt.client as mqtt
from chirpstack_api import gw

BROKER = sys.argv[1] if len(sys.argv) > 1 else "localhost"
NUESTRO_DEVEUI = os.environ.get("DEV_EUI", "0011223344556677").lower()   # DevEUI de tu nodo
TIPOS = {0: "JoinRequest", 1: "JoinAccept", 2: "UnconfirmedUp", 3: "UnconfirmedDown", 4: "ConfirmedUp", 5: "ConfirmedDown", 7: "Propietario"}

nuestras = set()            # DevAddr (hex) que ChirpStack asigno a nuestro nodo
cont = {"total": 0, "nuestros": 0, "ajenos": 0, "joins": 0, "desde": time.time()}


def toa_ms(sf, bw_hz, n, cr=1, preamb=8, crc=True, hdr=True):
    """Tiempo en el aire LoRa (formula de Semtech AN1200.13)."""
    ts = (2 ** sf) / bw_hz
    de = 1 if (sf >= 11 and bw_hz == 125000) else 0
    num = 8 * n - 4 * sf + 28 + (16 if crc else 0) - (0 if hdr else 20)
    sim = 8 + max(math.ceil(num / (4 * (sf - 2 * de))) * (cr + 4), 0)
    return round(((preamb + 4.25) + sim) * ts * 1000, 1)


def le_hex(b):
    return b[::-1].hex()


def on_msg(c, u, msg):
    t = msg.topic
    try:
        if t.startswith("application/"):
            d = json.loads(msg.payload)
            if d.get("deviceInfo", {}).get("devEui") == NUESTRO_DEVEUI and d.get("devAddr"):
                nuestras.add(d["devAddr"].lower())
            return
        gid = t.split("/")[2]
        if t.endswith("/stats"):
            s = gw.GatewayStats(); s.ParseFromString(msg.payload)
            c.publish("planta/gateway/stats", json.dumps({
                "gw": gid, "t": time.time(), "rx": s.rx_packets_received, "rx_ok": s.rx_packets_received_ok,
                "tx_rec": s.tx_packets_received, "tx_emit": s.tx_packets_emitted}), retain=True)
            return
        if not t.endswith("/up"):
            return
        f = gw.UplinkFrame(); f.ParseFromString(msg.payload)
        p = f.phy_payload
        mt = p[0] >> 5 if p else -1
        o = {"gw": gid, "t": time.time(), "f_mhz": f.tx_info.frequency / 1e6, "ch": f.rx_info.channel,
             "sf": f.tx_info.modulation.lora.spreading_factor, "bw_khz": f.tx_info.modulation.lora.bandwidth / 1000,
             "rssi": f.rx_info.rssi, "snr": round(f.rx_info.snr, 1), "bytes": len(p), "tipo": TIPOS.get(mt, str(mt))}
        o["toa_ms"] = toa_ms(o["sf"], f.tx_info.modulation.lora.bandwidth or 125000, len(p))
        if mt == 0 and len(p) >= 23:
            o["deveui"] = le_hex(p[9:17]); o["nuestro"] = o["deveui"] == NUESTRO_DEVEUI; cont["joins"] += 1
        elif mt in (2, 4) and len(p) >= 5:
            o["devaddr"] = le_hex(p[1:5]); o["fcnt"] = int.from_bytes(p[6:8], "little"); o["nuestro"] = o["devaddr"] in nuestras
        else:
            o["nuestro"] = False
        cont["total"] += 1; cont["nuestros" if o["nuestro"] else "ajenos"] += 1
        c.publish("planta/gateway/up", json.dumps(o))
        c.publish("planta/gateway/info", json.dumps({"gw": gid, "ip": "192.168.10.70", "servidor": "192.168.10.1:1700 (UDP)",
                  "fw": "1.0.4", "region": "US915 sub-banda 1 (canales 0-7 + 64)", "nuestras_devaddr": sorted(nuestras),
                  **cont}), retain=True)
    except Exception as ex:
        print("error:", t, ex)


try:   # DevAddr actual de nuestro nodo desde la base de ChirpStack (si no, se aprende del primer evento)
    import subprocess
    r = subprocess.run(["docker", "exec", os.environ.get("CHIRPSTACK_PG", "chirpstack-postgres"), "psql", "-U", "chirpstack", "-d", "chirpstack", "-tAc",
                        f"select encode(dev_addr,'hex') from device where encode(dev_eui,'hex')='{NUESTRO_DEVEUI}'"],
                       capture_output=True, text=True, timeout=10)
    if r.stdout.strip():
        nuestras.add(r.stdout.strip())
except Exception:
    pass

cl = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id="monitor-gateway")
cl.on_message = on_msg
cl.on_connect = lambda c, u, fl, rc, pr=None: c.subscribe([("us915_0/gateway/+/event/+", 0), ("application/+/device/+/event/up", 0)])
cl.connect(BROKER, 1883)
print(f"monitor del gateway en {BROKER}:1883 -> planta/gateway/#")
cl.loop_forever()
