"""Genera nodered/data/flows.json: pestañas Supervisión (N2) y Gestión (N3) + tablero único «Planta».
Uso: python nodered/generar_flujos.py   (luego: docker compose restart node-red)

Las direcciones son los nombres de los servicios de docker-compose.yml (la red de Docker los resuelve).
Se pueden cambiar con variables de entorno al generar: OPCUA_URL, MQTT_HOST, ODOO_URL."""
import json, os, pathlib
AQUI = pathlib.Path(__file__).parent
EQ = json.load(open(AQUI.parent / "odoo" / "equipos.json"))
OPCUA_URL = os.environ.get("OPCUA_URL", "opc.tcp://opcua-py:4840/lab/")
MQTT_HOST = os.environ.get("MQTT_HOST", "tab-broker")
ODOO_URL = os.environ.get("ODOO_URL", "http://odoo:8069/jsonrpc")
N = []
def add(**k): N.append(k); return k["id"]
def fn(id, z, name, func, x, y, outputs=1, wires=None):
    return add(id=id, type="function", z=z, name=name, func=func, outputs=outputs, noerr=0, initialize="", finalize="", libs=[], x=x, y=y, wires=wires or [[] for _ in range(outputs)])
def inj(id, z, name, x, y, wires, repeat="", once=False, delay=0.1, payload="", topic=""):
    return add(id=id, type="inject", z=z, name=name, props=[{"p": "payload"}, {"p": "topic", "vt": "str"}], repeat=str(repeat), crontab="", once=once,
               onceDelay=delay, topic=topic, payload=payload, payloadType="date" if payload == "" else "str", x=x, y=y, wires=[wires])
def tab(id, label): add(id=id, type="tab", label=label, disabled=False, info="")

tab("tabS", "Supervisión"); tab("tabG", "Gestión")
add(id="ep", type="OpcUa-Endpoint", endpoint=OPCUA_URL, secpol="None", secmode="None", none=True, login=False, usercert=False, usercertificate="", userprivatekey="", name="opcua-py")
add(id="brk", type="mqtt-broker", name="tab-broker", broker=MQTT_HOST, port="1883", clientid="", autoConnect=True, usetls=False, protocolVersion="4", keepalive="60", cleansession=True, birthTopic="", closeTopic="", willTopic="")
# ---- tablero unico ----
add(id="uitab", type="ui_tab", name="Planta", icon="dashboard", order=1, disabled=False, hidden=False)
add(id="gB", type="ui_group", name="EB-01 Bombeo", tab="uitab", order=1, disp=True, width="6", collapse=False)
add(id="gT", type="ui_group", name="TR-01 Tanque", tab="uitab", order=2, disp=True, width="6", collapse=False)
def ui_text(id, group, order, label, name, x, y):
    return add(id=id, type="ui_text", z="tabS", group=group, order=order, width=6, height=1, name=name, label=label, format="{{msg.payload}}", layout="row-spread", x=x, y=y, wires=[])
def ui_gauge(id, group, order, title, label, mn, mx, s1, s2, name, x, y):
    return add(id=id, type="ui_gauge", z="tabS", name=name, group=group, order=order, width=6, height=4, gtype="gage", title=title, label=label, format="{{value}}",
               min=mn, max=mx, colors=["#00b500", "#e6e600", "#ca3838"], seg1=s1, seg2=s2, diff=False, className="", x=x, y=y, wires=[])
def ui_badge(id, group, order, name, x, y):
    html = ('<div style="padding:6px;border-radius:6px;text-align:center;font-weight:bold;color:#fff" '
            'ng-style="{background: (msg.payload.sin ? \'#c0392b\' : \'#2e7d32\')}">{{msg.payload.txt}}</div>')
    return add(id=id, type="ui_template", z="tabS", group=group, name=name, order=order, width=6, height=1, format=html, storeOutMessages=True, fwdInMessages=True, resendOnRefresh=True, templateScope="local", className="", x=x, y=y, wires=[[]])
def ui_chart(id, group, order, label, mn, mx, name, x, y):
    return add(id=id, type="ui_chart", z="tabS", name=name, group=group, order=order, width=6, height=3, label=label, chartType="line", legend="false", xformat="HH:mm:ss",
               interpolate="linear", nodata="sin datos", dot=False, ymin=str(mn), ymax=str(mx), removeOlder=5, removeOlderPoints="", removeOlderUnit="60", cutout=0, useOneColor=False,
               useUTC=False, colors=["#1f77b4", "#aec7e8", "#ff7f0e", "#2ca02c", "#98df8a", "#d62728", "#ff9896", "#9467bd", "#c5b0d5"], outputs=1, useDifferentColor=False, className="", x=x, y=y, wires=[[]])

# =================== SUPERVISION (Nivel 2) ===================
# --- camino cableado: OPC UA (suscripcion) -> MQTT planta/bombeo/... y tablero
inj("iniS", "tabS", "al iniciar (3 s)", 130, 60, ["fItems"], once=True, delay=3)
fn("fItems", "tabS", "suscribir 4 NodeId de Bombeo", """const ids = ['Presion','BombaMarcha','Bomba','Alarma'];
return [ids.map(n => ({action: 'subscribe', topic: 'ns=2;s=Bombeo.' + n}))];""", 360, 60, wires=[["opcSub"]])
add(id="opcSub", type="OpcUa-Client", z="tabS", endpoint="ep", action="subscribe", deadbandtype="a", deadbandvalue=1, time=1, timeUnit="s", certificate="n", localfile="", localkeyfile="",
    securitymode="None", securitypolicy="None", useTransport=False, maxChunkCount=1, maxMessageSize=8192, receiveBufferSize=8192, sendBufferSize=8192, setstatusandtime=False,
    keepsessionalive=False, name="OPC UA: suscripción Bombeo", applicationName="", applicationUri="", x=600, y=60, wires=[["fOpc"], [], []])
fn("fOpc", "tabS", "OPC UA → MQTT y tablero", """const clave = String(msg.topic || '').split('.').pop();   // Presion | BombaMarcha | Bomba | Alarma
const v = Number(msg.payload);
const g = global.get('bombeo') || {};
g[clave] = v; g.t_notif = Date.now(); global.set('bombeo', g);
const o = [null, null, null, null, null];
if (clave === 'Presion')     { o[0] = {topic: 'planta/bombeo/presion', payload: v}; o[1] = {payload: +(v * 10 / 1023).toFixed(2)}; }
if (clave === 'BombaMarcha') { o[0] = {topic: 'planta/bombeo/bomba',   payload: v, retain: true}; o[2] = {payload: v ? 'EN MARCHA' : 'PARADA'}; }
if (clave === 'Alarma')      { o[0] = {topic: 'planta/bombeo/alarma',  payload: v, retain: true}; o[3] = {payload: v ? 'ALARMA (protección del PLC)' : 'normal'}; }
if (clave === 'Presion' || clave === 'Alarma') o[4] = {payload: {alarma: g.Alarma || 0, presion: g.Presion || 0}};
return o;""", 840, 60, outputs=5, wires=[["mqttB"], ["uiPres", "chPres"], ["uiBomba"], ["uiAlarmaB"], ["lnkB"]])
add(id="mqttB", type="mqtt out", z="tabS", name="planta/bombeo/…", topic="", qos="0", retain="", respTopic="", contentType="", userProps="", correl="", expiry="", broker="brk", x=1090, y=20, wires=[])
ui_gauge("uiPres", "gB", 1, "Presión de impulsión", "bar", 0, 10, 7, 8, "presión [bar]", 1090, 60)
ui_chart("chPres", "gB", 2, "Presión (bar)", 0, 10, "presión (histórico)", 1100, 100)
ui_text("uiBomba", "gB", 3, "Bomba B-101", "bomba", 1080, 140)
ui_text("uiAlarmaB", "gB", 4, "Alarma", "alarma bomba", 1080, 180)
add(id="lnkB", type="link out", z="tabS", name="señal bombeo → Gestión", mode="link", links=["lnkBin"], x=1080, y=220)
# --- vigilancia del camino cableado: lectura periodica + estado y marca de origen (distingue 'no cambia' de 'PLC no responde')
inj("injPoll", "tabS", "cada 2 s", 130, 300, ["fRd"], repeat=2)
fn("fRd", "tabS", "leer Bombeo.Presion", "return {action: 'read', topic: 'ns=2;s=Bombeo.Presion'};", 330, 300, wires=[["opcRd"]])
add(id="opcRd", type="OpcUa-Client", z="tabS", endpoint="ep", action="read", deadbandtype="a", deadbandvalue=1, time=10, timeUnit="s", certificate="n", localfile="", localkeyfile="",
    securitymode="None", securitypolicy="None", useTransport=False, maxChunkCount=1, maxMessageSize=8192, receiveBufferSize=8192, sendBufferSize=8192, setstatusandtime=False,
    keepsessionalive=True, name="OPC UA: lectura periódica", applicationName="", applicationUri="", x=560, y=300, wires=[["fVig"], ["fVigErr"], []])
fn("fVig", "tabS", "estado y marca de origen", """const nombre = (msg.statusCode && (msg.statusCode.name || msg.statusCode.toString())) || 'desconocido';
const g = global.get('bombeo') || {};
const src = msg.sourceTimestamp ? new Date(msg.sourceTimestamp).getTime() : 0;
g.status = nombre; g.src_ts = src; g.t_lectura = Date.now();
if (nombre === 'Good') g.t_ultimo_bueno = src || Date.now();   // la marca de ORIGEN, no la de llegada
global.set('bombeo', g);
return null;""", 800, 290)
fn("fVigErr", "tabS", "lectura fallida (servidor OPC UA no responde)", """const g = global.get('bombeo') || {};
g.status = 'SinConexionOPCUA'; global.set('bombeo', g); return null;""", 830, 340)
# --- camino de radio: trio de la practica LoRaWAN (Parte V) + antiguedad con ts_nodo
add(id="mqttUp", type="mqtt in", z="tabS", name="ChirpStack up", topic="application/+/device/+/event/up", qos="0", datatype="json", broker="brk", nl=False, rap=True, rh=0, inputs=0, x=130, y=460, wires=[["fL10", "fTan"]])
fn("fL10", "tabS", "L10.6 a planta/lorawan", """// Practica L10 - Listado L10.6 (reutilizado tal cual): traduce el ascendente decodificado a los topicos planta/lorawan/...
let up = msg.payload;
let d = up.uplink_message ? up.uplink_message.decoded_payload : up.object;
if (!d) { return null; }
let meta = up.uplink_message ? up.uplink_message.rx_metadata[0] : up.rxInfo[0];
return [[
  { topic: "planta/lorawan/temperatura", payload: d.temperatura },
  { topic: "planta/lorawan/nivel", payload: d.nivel },
  { topic: "planta/lorawan/alarma", payload: (d.alarma_temp || d.alarma_nivel) ? 1 : 0 },
  { topic: "planta/lorawan/calidad", payload: { rssi: meta.rssi, snr: meta.snr, medio: "LoRaWAN", ts_nodo: d.ts_iso } }
]];""", 400, 440, wires=[["mqttL"]])
add(id="mqttL", type="mqtt out", z="tabS", name="planta/lorawan/…", topic="", qos="0", retain="false", respTopic="", contentType="", userProps="", correl="", expiry="", broker="brk", x=660, y=440, wires=[])
fn("fTan", "tabS", "TR-01: antigüedad con ts_nodo y señales", """const d = (msg.payload || {}).object; if (!d) return null;
const t = global.get('tanque') || {};
const tsn = Number(d.ts_nodo);
let ref;                                                   // instante de la muestra en reloj de pared (ms)
if (tsn > 1.5e9) ref = tsn * 1000;                          // nodo con RTC DS3231: ts_nodo ya es epoch
else {                                                     // Heltec sin RTC: ts_nodo = segundos desde su arranque
  if (t.ts_prev === undefined || tsn < t.ts_prev) t.offset = Date.now() - tsn * 1000;   // calibra al primer ascendente tras cada arranque
  ref = t.offset + tsn * 1000;
}
Object.assign(t, {ts_prev: tsn, t_muestra: ref, t_rx: Date.now(), temperatura: d.temperatura, nivel: d.nivel, alarma_temp: !!d.alarma_temp, alarma_nivel: !!d.alarma_nivel});
global.set('tanque', t);
const al = [d.alarma_temp ? 'TEMP' : '', d.alarma_nivel ? 'NIVEL' : ''].filter(Boolean).join(' + ');
return [{payload: d.nivel}, {payload: d.temperatura}, {payload: al ? 'ALARMA ' + al : 'normal'},
        {payload: {alarma_temp: !!d.alarma_temp, alarma_nivel: !!d.alarma_nivel, nivel: d.nivel, temperatura: d.temperatura, ts_nodo: tsn}}];""",
   420, 520, outputs=4, wires=[["uiNivel", "chNivel"], ["uiTemp"], ["uiAlarmaT"], ["lnkT"]])
ui_gauge("uiNivel", "gT", 1, "Nivel", "%", 0, 100, 20, 90, "nivel [%]", 700, 500)
ui_chart("chNivel", "gT", 2, "Nivel (%)", 0, 100, "nivel (histórico)", 700, 540)
ui_gauge("uiTemp", "gT", 3, "Temperatura", "°C", 0, 40, 5, 30, "temperatura [°C]", 710, 580)
ui_text("uiAlarmaT", "gT", 4, "Alarmas", "alarmas tanque", 700, 620)
add(id="lnkT", type="link out", z="tabS", name="señal tanque → Gestión", mode="link", links=["lnkTin"], x=700, y=660, wires=[])
# --- vigilante 1 s: antiguedad y aviso 'sin datos'
inj("injVig", "tabS", "cada 1 s", 130, 760, ["fVigil"], repeat=1)
fn("fVigil", "tabS", "antigüedad y «sin datos»", """const LIM_B = 10, LIM_T = 30;   // s. Bombeo: el PLC se lee cada 1 s -> 10 s. Tanque: envio cada ~6 s -> 30 s (5 periodos)
const b = global.get('bombeo') || {}, t = global.get('tanque') || {};
const eb = b.t_ultimo_bueno ? (Date.now() - b.t_ultimo_bueno) / 1000 : null;
const et = t.t_muestra ? (Date.now() - t.t_muestra) / 1000 : null;
const sb = eb === null || eb > LIM_B || (b.status && b.status !== 'Good');
const st = et === null || et > LIM_T;
global.set('sin_datos', {bombeo: sb, tanque: st, edad_bombeo: eb, edad_tanque: et, estado_bombeo: b.status || '-'});
return [{payload: eb === null ? '—' : eb.toFixed(1) + ' s'}, {payload: {sin: sb, txt: sb ? 'SIN DATOS (' + (b.status || '-') + ')' : 'datos al día'}},
        {payload: et === null ? '—' : et.toFixed(0) + ' s'}, {payload: {sin: st, txt: st ? 'SIN DATOS' : 'datos al día'}}];""", 380, 760, outputs=4,
   wires=[["uiEdadB"], ["uiSinB"], ["uiEdadT"], ["uiSinT"]])
ui_text("uiEdadB", "gB", 5, "Antigüedad del dato", "edad bombeo", 700, 720)
ui_badge("uiSinB", "gB", 6, "sin datos bombeo", 700, 760)
ui_text("uiEdadT", "gT", 5, "Antigüedad del dato (ts_nodo)", "edad tanque", 700, 800)
ui_badge("uiSinT", "gT", 6, "sin datos tanque", 700, 840)

# =================== GESTION (Nivel 3) ===================
add(id="lnkBin", type="link in", z="tabG", name="señal bombeo", links=["lnkB"], x=100, y=60, wires=[["gDbgB"]])
add(id="lnkTin", type="link in", z="tabG", name="señal tanque", links=["lnkT"], x=100, y=260, wires=[["fR2", "gDbgT"]])
add(id="gDbgB", type="debug", z="tabG", name="Bombeo.Alarma + presión", active=True, tosidebar=True, console=False, complete="payload", targetType="msg", x=330, y=40, wires=[])
add(id="gDbgT", type="debug", z="tabG", name="alarmas de cada ascendente", active=True, tosidebar=True, console=False, complete="payload", targetType="msg", x=350, y=300, wires=[])
inj("injR1", "tabG", "cada 1 s", 100, 140, ["fR1"], repeat=1)
fn("fR1", "tabG", "R1: Bombeo.Alarma = 1 durante > 10 s", f"""const b = global.get('bombeo') || {{}}; const now = Date.now();
const st = flow.get('r1') || {{t0: null, ult: 0}};
if (!b.Alarma) {{ st.t0 = null; flow.set('r1', st); return null; }}
if (st.t0 === null) st.t0 = now;
flow.set('r1', st);
if (now - st.t0 <= 10000) return null;          // la alarma debe sostenerse mas de 10 s
if (now - st.ult < 5000) return null;           // pregunta a Odoo como maximo cada 5 s
st.ult = now; flow.set('r1', st);
const bar = (b.Presion * 10 / 1023).toFixed(1);
return {{cand: {{codigo: 'B-101', equipo_id: {EQ['B-101']}, prioridad: '3', camino: 'Modbus TCP > OPC UA > Node-RED (EB-01)',
  name: 'B-101 · R1 sobrepresión ' + bar + ' bar (' + b.Presion + ' cuentas)',
  valor: bar + ' bar (' + b.Presion + ' cuentas)', umbral: 'presión > 818 cuentas (8,0 bar), alarma > 10 s'}}}};""", 340, 140, wires=[["fIni"]])
fn("fR2", "tabG", "R2: ascendente con alarma_temp o alarma_nivel", f"""const m = msg.payload;
if (!(m.alarma_temp || m.alarma_nivel)) return null;
const motivo = [m.alarma_nivel ? 'nivel' : '', m.alarma_temp ? 'temperatura' : ''].filter(Boolean).join(' y ');
return {{cand: {{codigo: 'TR-01', equipo_id: {EQ['TR-01']}, prioridad: '2', camino: 'LoRaWAN > ChirpStack > MQTT > Node-RED (TR-01)',
  name: 'TR-01 · R2 alarma de ' + motivo + ': nivel ' + m.nivel + ' %, temp ' + m.temperatura + ' C',
  valor: 'nivel ' + m.nivel + ' %, temperatura ' + m.temperatura + ' C', umbral: 'temperatura fuera de [5, 30] C o nivel fuera de [20, 90] %'}}}};""", 420, 260, wires=[["fIni"]])
fn("fIni", "tabG", "Odoo: guarda anti-concurrencia", """const c = msg.cand.codigo, k = 'pend_' + c;
const p = flow.get(k) || 0;
if (Date.now() - p < 60000) return null;        // consulta en curso (la primera llamada a Odoo en frio puede tardar): evita carreras
flow.set(k, Date.now());
msg.uid = flow.get('uid');
msg.paso = msg.uid ? 'count' : 'login';
return msg;""", 700, 200, wires=[["fArm"]])
fn("fArm", "tabG", "Odoo: armar JSON-RPC", """const BD = env.get('ODOO_DB') || 'banco', USR = env.get('ODOO_USER') || 'admin', PWD = env.get('ODOO_PWD') || 'admin';
const c = msg.cand; let service, method, args;
if (msg.paso === 'listar') { service = 'object'; method = 'execute_kw';
  args = [BD, msg.uid, PWD, 'maintenance.request', 'search_read', [[['stage_id.done', '=', false]]], {fields: ['id', 'name', 'equipment_id', 'priority', 'stage_id'], order: 'id desc', limit: 10}]; }
else if (msg.paso === 'login') { service = 'common'; method = 'login'; args = [BD, USR, PWD]; }
else if (msg.paso === 'count') { service = 'object'; method = 'execute_kw';
  args = [BD, msg.uid, PWD, 'maintenance.request', 'search_count', [[['equipment_id', '=', c.equipo_id], ['stage_id.done', '=', false]]]]; }
else { service = 'object'; method = 'execute_kw';
  args = [BD, msg.uid, PWD, 'maintenance.request', 'create', [[{
    name: c.name, equipment_id: c.equipo_id, maintenance_type: 'corrective', priority: c.prioridad,
    description: '<p>Valor medido: ' + c.valor + '<br/>Umbral: ' + c.umbral + '<br/>Hora del evento: ' + new Date().toISOString() + '<br/>Camino: ' + c.camino + '</p>' }]]]; }
msg.payload = {jsonrpc: '2.0', method: 'call', params: {service: service, method: method, args: args}, id: Date.now()};
msg.headers = {'Content-Type': 'application/json'};
return msg;""", 920, 200, wires=[["httpOdoo"]])
add(id="httpOdoo", type="http request", z="tabG", name="POST /jsonrpc (Odoo 8069)", method="POST", ret="obj", paytoqs="ignore", url=ODOO_URL,
    tls="", persist=False, proxy="", insecureHTTPParser=False, authType="", senderr=False, headers=[], x=1150, y=200, wires=[["fRes"]])
fn("fRes", "tabG", "Odoo: leer result / error", """const c = msg.cand.codigo, r = msg.payload;
if (msg.paso === 'listar') { if (!r || r.error || !Array.isArray(r.result)) return null;
  const ab = r.result.map(x => ({id: x.id, titulo: x.name, equipo: x.equipment_id ? x.equipment_id[1] : '', prioridad: x.priority, etapa: x.stage_id ? x.stage_id[1] : ''}));
  return [null, null, null, {topic: 'planta/erp/abiertas', payload: ab, retain: true}]; }
const fin = () => flow.set('pend_' + c, 0);
const ui = (t) => { const o = [null, null, null, null]; o[c === 'B-101' ? 1 : 2] = {payload: t}; return o; };
if (!r || r.error) { fin(); const e = r && r.error ? (r.error.data ? r.error.data.message : r.error.message) : 'sin respuesta (' + msg.statusCode + ')';
  node.warn('Odoo: ' + e); if (r && r.error) flow.set('uid', null); return ui('Odoo ERROR: ' + e); }
if (msg.paso === 'login') { if (!r.result) { fin(); return ui('Odoo: usuario o clave incorrectos'); } flow.set('uid', r.result); msg.uid = r.result; msg.paso = msg.siguiente || 'count'; return [msg, null, null, null]; }
if (msg.paso === 'count') {
  if (r.result > 0) { fin(); return ui(c + ': ya hay ' + r.result + ' solicitud(es) abierta(s); no se crea otra'); }
  msg.paso = 'create'; return [msg, null, null, null]; }
const id = Array.isArray(r.result) ? r.result[0] : r.result; fin();
const eco = {topic: 'planta/erp/solicitud', payload: {id: id, equipo: c, motivo: msg.cand.name}};
const o = ui('Solicitud #' + id + ' creada: ' + msg.cand.name); o[3] = eco; return o;""", 1380, 200, outputs=4,
   wires=[["fArm"], ["uiOdooB"], ["uiOdooT"], ["mqttE"]])
inj("injLista", "tabG", "cada 5 s", 100, 400, ["fLista"], repeat=5)
fn("fLista", "tabG", "Odoo: solicitudes abiertas → planta/erp/abiertas (gemelo 3D)", """const uid = flow.get('uid');
msg.cand = {codigo: 'LISTA'}; msg.uid = uid; msg.paso = uid ? 'listar' : 'login'; msg.siguiente = 'listar';
return msg;""", 360, 400, wires=[["fArm"]])
ui_text("uiOdooB", "gB", 7, "Odoo (última acción)", "odoo bombeo", 1620, 180); N[-1]["z"] = "tabG"
ui_text("uiOdooT", "gT", 7, "Odoo (última acción)", "odoo tanque", 1620, 220); N[-1]["z"] = "tabG"
add(id="mqttE", type="mqtt out", z="tabG", name="planta/erp/solicitud (+ abiertas)", topic="", qos="0", retain="", respTopic="", contentType="", userProps="", correl="", expiry="", broker="brk", x=1640, y=270, wires=[])
(AQUI / "data").mkdir(exist_ok=True)
json.dump(N, open(AQUI / "data" / "flows.json", "w", encoding="utf8", newline="\n"), ensure_ascii=False, indent=1)
print(len(N), "nodos")
