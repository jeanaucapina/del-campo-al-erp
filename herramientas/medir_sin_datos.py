"""Cronometra cuánto tarda el tablero en marcar «SIN DATOS» tras apagar un equipo.
Lee cada 0,5 s el estado del vigilante de Node-RED (contexto global `sin_datos`) y los ascendentes del tanque por MQTT.

  python medir_sin_datos.py tanque     # apagas el nodo del tanque (PRG 1 s -> RADIO OFF)
  python medir_sin_datos.py bombeo     # cortas la red del PLC (panel «Desconectar» o PRG 2 s)

Corre hasta que el vigilante marca «sin datos» y luego espera la recuperación (Ctrl+C para terminar).
Escribe evidencias/sin_datos_<equipo>.txt.
"""
import json, sys, time, threading, urllib.request, pathlib
import paho.mqtt.client as mqtt

eq = sys.argv[1] if len(sys.argv) > 1 else "tanque"
tema = "planta/lorawan/nivel" if eq == "tanque" else "planta/bombeo/presion"
ult = {"t": time.time()}
lin = []

def log(s):
    s = time.strftime("%H:%M:%S ") + s
    print(s, flush=True); lin.append(s)

c = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
c.on_message = lambda *_: ult.__setitem__("t", time.time())
c.connect("localhost", 1883); c.subscribe(tema); c.loop_start()

def estado():
    u = "http://localhost:1880/context/global/sin_datos?store=memory"
    return json.loads(json.loads(urllib.request.urlopen(u, timeout=3).read())["msg"])

log(f"vigilando «{eq}» (tema {tema}). Apaga el equipo cuando quieras.")
t_corte = None; t_sin = None; t_vuelta = None; previo = False; fin = False
while not fin:
    try:
        e = estado()
    except Exception as ex:
        time.sleep(1); continue
    sin = e["tanque"] if eq == "tanque" else e["bombeo"]
    edad = e["edad_tanque"] if eq == "tanque" else e["edad_bombeo"]
    silencio = time.time() - ult["t"]
    if t_corte is None and silencio > (20 if eq == "tanque" else 4):
        t_corte = ult["t"]
        log(f"último dato recibido hace {silencio:.1f} s (= instante del corte, ±1 envío)")
    if sin and not previo and t_sin is None:
        t_sin = time.time()
        d = t_sin - (t_corte or ult["t"])
        log(f"=== SIN DATOS activado: {d:.1f} s después del último dato | edad en el tablero {edad:.1f} s | estado bombeo: {e['estado_bombeo']}")
    if t_sin and not sin and t_vuelta is None:
        t_vuelta = time.time()
        log(f"=== datos al día otra vez: {t_vuelta - t_sin:.1f} s después de «sin datos»")
        fin = True
    previo = sin
    time.sleep(0.5)

log("listo")
pathlib.Path(__file__).with_name("evidencias").joinpath(f"sin_datos_{eq}.txt").write_text("\n".join(lin) + "\n", encoding="utf-8")
