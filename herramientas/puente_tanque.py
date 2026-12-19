"""Puente USB <-> web para el nodo LoRaWAN del tanque TR-01 (Nodo_Tanque_V3).

El nodo no tiene WiFi: este programa corre en el PC, abre su puerto serie y expone una
API HTTP pequena para el panel del tanque (gemelo3d/tanque.html) y el gemelo 3D.

  GET  /api/estado            -> JSON con lo que el nodo tiene fijado y su ultimo envio
  GET  /api/log               -> ultimas lineas del monitor serie
  POST /api/nivel?v=55.5      -> fija el nivel (%) en el nodo (apaga la simulacion)
  POST /api/temp?v=25         -> fija la temperatura (C)
  POST /api/sim?on=1|0        -> caminata aleatoria del nodo
  POST /api/lorawan           -> pone el nodo en modo LoRaWAN
  POST /api/reset             -> reinicia la placa (nueva union OTAA: evento join en ChirpStack)

Lo que el nodo FIJA aqui solo llega a ChirpStack/Node-RED/Odoo en su siguiente envio
por radio: el panel muestra las dos cosas para que se vea el camino real.

Uso:  python puente_tanque.py [COM8] [8701]     (cierra el puerto antes de grabar el nodo)
Solo escucha en 127.0.0.1 (no expone el puerto fuera del PC).
"""
import json, re, sys, threading, time
from collections import deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs

import serial

PUERTO = sys.argv[1] if len(sys.argv) > 1 else "COM8"
HTTP = int(sys.argv[2]) if len(sys.argv) > 2 else 8701

E = {"conectado": False, "nivel": None, "temp": None, "sim": None, "modo": None, "unido": None,
     "devaddr": None, "tx": 0, "ult": "", "ult_tx_pc": None, "puerto": PUERTO}
LOG = deque(maxlen=60)
cerrojo = threading.Lock()
ser = None

R_EST = re.compile(r"\[ESTADO\] nivel=([\d.]+) temp=([\d.]+) sim=(\d) modo=(\d) unido=(\d) devaddr=([0-9A-F]+) tx=(\d+) ult=(.*)")
R_TRAMA = re.compile(r"\[TRAMA\].*temp=([\d.]+) C nivel=([\d.]+)")


def lector():
    global ser
    while True:
        try:
            if ser is None:
                s = serial.Serial()
                s.port, s.baudrate, s.timeout = PUERTO, 115200, 1
                s.dtr = False; s.rts = False          # no reiniciar la placa al abrir
                s.open(); ser = s
                with cerrojo: E["conectado"] = True
                enviar("estado")
            linea = ser.readline().decode("utf-8", "replace").strip()
            if not linea:
                continue
            LOG.append(time.strftime("%H:%M:%S ") + linea)
            m = R_EST.search(linea)
            with cerrojo:
                if m:
                    E.update(nivel=float(m[1]), temp=float(m[2]), sim=m[3] == "1", modo=int(m[4]),
                             unido=m[5] == "1", devaddr=m[6], tx=int(m[7]), ult=m[8].strip())
                elif (m := R_TRAMA.search(linea)):
                    E.update(temp=float(m[1]), nivel=float(m[2]))
                elif linea.startswith("[TX] enviado"):
                    E["ult_tx_pc"] = time.time()
                elif "Union completada" in linea:
                    E["unido"] = True
        except Exception as ex:                      # placa desconectada o puerto ocupado
            with cerrojo: E["conectado"] = False
            LOG.append(time.strftime("%H:%M:%S ") + f"[PUENTE] {ex}")
            try:
                ser and ser.close()
            except Exception:
                pass
            ser = None
            time.sleep(3)


escritura = threading.Lock()


def enviar(cmd):
    if ser is None:
        return False
    with escritura:                                  # dos peticiones a la vez no se mezclan
        ser.write((cmd + "\n").encode()); ser.flush(); time.sleep(0.05)
    LOG.append(time.strftime("%H:%M:%S ") + "> " + cmd)
    return True


def num(q, k, lo=0.0, hi=100.0):
    v = float(q[k][0]); return max(lo, min(hi, v))


class H(BaseHTTPRequestHandler):
    def log_message(self, *a): pass

    def cab(self, code=200, tipo="application/json"):
        self.send_response(code)
        self.send_header("Content-Type", tipo)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.end_headers()

    def do_OPTIONS(self): self.cab(204)

    def do_GET(self):
        u = urlparse(self.path)
        if u.path == "/api/estado":
            with cerrojo: d = dict(E)
            self.cab(); self.wfile.write(json.dumps(d).encode())
        elif u.path == "/api/log":
            self.cab(); self.wfile.write(json.dumps(list(LOG)).encode())
        else:
            self.cab(404); self.wfile.write(b"{}")

    def do_POST(self):
        u = urlparse(self.path); q = parse_qs(u.query)
        try:
            if u.path == "/api/nivel":   ok = enviar(f"nivel {num(q, 'v'):.1f}")
            elif u.path == "/api/temp":  ok = enviar(f"temp {num(q, 'v'):.1f}")
            elif u.path == "/api/sim":   ok = enviar("sim on" if q.get("on", ["1"])[0] == "1" else "sim off")
            elif u.path == "/api/lorawan": ok = enviar("lorawan")
            elif u.path == "/api/reset":    # pulso en EN (RTS del CP2102) = boton RST: el nodo arranca y se une de nuevo (join)
                ok = ser is not None
                if ok:
                    with escritura:
                        ser.rts = True; time.sleep(0.2); ser.rts = False
            else: self.cab(404); self.wfile.write(b'{"ok":false}'); return
        except (KeyError, ValueError):
            self.cab(400); self.wfile.write(b'{"ok":false}'); return
        self.cab(200 if ok else 503); self.wfile.write(json.dumps({"ok": ok}).encode())


if __name__ == "__main__":
    threading.Thread(target=lector, daemon=True).start()
    print(f"Puente del tanque: {PUERTO} <-> http://127.0.0.1:{HTTP}/api/estado")
    ThreadingHTTPServer(("127.0.0.1", HTTP), H).serve_forever()
