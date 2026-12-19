"""
Simulador del PLC de bombeo (Controllino Mega) de la Practica Final.
Autores: J. Aucapina. Misma logica que el sketch real (PF.7, pasos 6-7):
  reg0 presion P1 (0-1023)   reg1 bomba en marcha (R0)   reg4 orden de la bomba (R0, FC6)
  reg5 baliza de alarma (R1) | I16 marcha, I17 paro, I18 rearme
  Proteccion: P > 818 -> para la bomba y enclava alarma; se libera con I18 y P < 716.
La logica corre en cada ciclo (50 ms), haya o no cliente Modbus (trampa del esqueleto, PF.7.2).
Panel web en :8700 para mover P1, pulsar I16-I18 y "desconectar el Ethernet" (cierra el puerto 502).
"""
import asyncio, json, os, random, threading, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pymodbus.datastore import ModbusSequentialDataBlock, ModbusSlaveContext, ModbusServerContext
from pymodbus.server import ModbusTcpServer

UMBRAL_ALTO, UMBRAL_BAJO = 818, 716
S = {"p1": 300, "marcha": 0, "alarma": 0, "red": True, "i16": 0, "i17": 0, "i18": 0, "auto_ruido": True}
block = ModbusSequentialDataBlock(0, [0] * 16)
ctx = ModbusServerContext(slaves=ModbusSlaveContext(hr=block, ir=block, zero_mode=True), single=True)
# unidad 1: con single=True responde a cualquier unit id, igual que el Controllino con ArduinoModbus(1)

def logica():
    orden_prev = 0
    while True:
        p = S["p1"] + (random.randint(-2, 2) if S["auto_ruido"] else 0)
        p = max(0, min(1023, p))
        orden = block.getValues(4, 1)[0]            # reg4: orden vigente (red o local)
        if S["i16"]: orden = 1; S["i16"] = 0
        if S["i17"]: orden = 0; S["i17"] = 0
        if p > UMBRAL_ALTO:                          # la proteccion prevalece sobre cualquier orden
            S["alarma"] = 1; orden = 0
        if S["alarma"] and S["i18"] and p < UMBRAL_BAJO:
            S["alarma"] = 0
        S["i18"] = 0
        if S["alarma"]: orden = 0
        S["marcha"] = 1 if orden else 0
        block.setValues(0, [p]); block.setValues(1, [S["marcha"]])
        block.setValues(4, [orden]); block.setValues(5, [S["alarma"]])
        block.setValues(2, [block.getValues(2, 1)[0] + 0])
        time.sleep(0.05)

PAGINA = """<!doctype html><meta charset=utf-8><title>PLC de bombeo (simulado)</title>
<style>body{font:16px system-ui;background:#10161d;color:#e6edf3;max-width:560px;margin:24px auto;padding:0 12px}
h1{font-size:20px}.k{background:#1b2530;border-radius:10px;padding:12px 16px;margin:10px 0}button{font-size:16px;padding:10px 16px;margin:4px;border:0;border-radius:8px;background:#2f6fed;color:#fff;cursor:pointer}
button.r{background:#d1453b}button.g{background:#2e9e5b}input[type=range]{width:100%}.v{font-size:28px;font-weight:700}.al{color:#ff6b6b}.ok{color:#5ed38a}</style>
<h1>Controllino Mega (simulado) &middot; 192.168.10.11:502</h1>
<div class=k>P1 (A0): <span class=v id=p>-</span> cuentas = <span id=b>-</span> bar<input id=s type=range min=0 max=1023 value=300 oninput="setp(this.value)"></div>
<div class=k>Bomba B-101 (R0): <span class=v id=m>-</span> &nbsp; Alarma (R1): <span class=v id=a>-</span><br>
<button class=g onclick="bt('i16')">I16 Marcha</button><button class=r onclick="bt('i17')">I17 Paro</button><button onclick="bt('i18')">I18 Rearme</button></div>
<div class=k>Red Ethernet: <span class=v id=r>-</span><br><button class=r onclick="net(false)">Desconectar cable</button><button class=g onclick="net(true)">Reconectar</button></div>
<script>
async function g(){const e=await (await fetch('/api/estado')).json();p.textContent=e.p1;b.textContent=(e.p1*10/1023).toFixed(1);
m.textContent=e.marcha?'EN MARCHA':'parada';m.className='v '+(e.marcha?'ok':'');a.textContent=e.alarma?'ALARMA':'normal';a.className='v '+(e.alarma?'al':'ok');
r.textContent=e.red?'conectada':'DESCONECTADA';r.className='v '+(e.red?'ok':'al')}
function setp(v){fetch('/api/p1?v='+v,{method:'POST'})}function bt(x){fetch('/api/boton?b='+x,{method:'POST'})}function net(x){fetch('/api/red?on='+(x?1:0),{method:'POST'})}
setInterval(g,500);g()</script>"""

class H(BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def _j(self, o, c=200):
        d = json.dumps(o).encode(); self.send_response(c)
        self.send_header("Content-Type", "application/json"); self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Content-Length", str(len(d))); self.end_headers(); self.wfile.write(d)
    def do_GET(self):
        if self.path.startswith("/api/estado"):
            return self._j({k: S[k] for k in ("p1", "marcha", "alarma", "red")} | {"regs": block.getValues(0, 6)})
        d = PAGINA.encode(); self.send_response(200); self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(d))); self.end_headers(); self.wfile.write(d)
    def do_POST(self):
        from urllib.parse import urlparse, parse_qs
        u = urlparse(self.path); q = parse_qs(u.query)
        if u.path == "/api/p1": S["p1"] = int(q["v"][0])
        elif u.path == "/api/boton": S[q["b"][0]] = 1
        elif u.path == "/api/red": S["red"] = q["on"][0] == "1"
        self._j({"ok": True})

async def servidor():
    srv = None
    while True:
        if S["red"] and srv is None:
            srv = ModbusTcpServer(ctx, address=("0.0.0.0", 502)); asyncio.create_task(srv.serve_forever()); print("Modbus TCP :502 arriba", flush=True)
        if not S["red"] and srv is not None:
            await srv.shutdown(); srv = None; print("Ethernet DESCONECTADO (502 cerrado)", flush=True)
        await asyncio.sleep(0.3)

threading.Thread(target=logica, daemon=True).start()
threading.Thread(target=lambda: ThreadingHTTPServer(("0.0.0.0", 8700), H).serve_forever(), daemon=True).start()
asyncio.run(servidor())
