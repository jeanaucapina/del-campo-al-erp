"""Simulador del proceso del tanque TR-01 (la «física»: el agua entra y sale).

La bomba B-101 vacía el tanque y la válvula V-01 lo llena. En la planta real eso lo hace el agua; aquí lo
reproduce este programa y se lo dice al nodo por LoRaWAN, sin USB:

    bomba (PLC, Modbus) ──► MQTT planta/bombeo/bomba ─┐
    válvula (gemelo)    ──► MQTT planta/tanque/valvula ┼► proceso_tanque.py ─► bajada LoRaWAN (fPort 10) ─► nodo
    nivel que subió el nodo (event/up)  ───────────────┘

Cada vez que el nodo sube un dato, se calcula el nivel nuevo y se encola una bajada de 3 bytes
(nivel en décimas de %, big-endian, + banderas bit0 = válvula, bit1 = bomba). En clase A el nodo la recibe
en su siguiente ventana de recepción. NO es una orden de control (el PLC no recibe nada): solo reproduce el
efecto físico. Declarado como desviación en el informe.

    python proceso_tanque.py [--salida 0.8] [--entrada 0.6] [--broker 127.0.0.1]
Velocidades en % de nivel por segundo.
"""
import argparse, base64, json, os, re, struct, subprocess, threading, time
import paho.mqtt.client as mqtt

ap = argparse.ArgumentParser()
ap.add_argument("--broker", default=os.environ.get("MQTT_HOST", "127.0.0.1")); ap.add_argument("--puerto", type=int, default=1883)
ap.add_argument("--salida", type=float, default=0.8, help="%/s que baja el nivel con la bomba en marcha")
ap.add_argument("--entrada", type=float, default=0.6, help="%/s que sube el nivel con la válvula abierta")
a = ap.parse_args()

PG = os.environ.get("CHIRPSTACK_PG", "chirpstack-postgres")   # contenedor postgres de ChirpStack (modo hardware)
def vaciar_cola(eui):
    """La pasarela Microchip no devuelve TX_ACK y ChirpStack deja la bajada como pendiente: el nodo recibiría siempre
    la primera. Se vacía la cola de ese nodo antes de encolar la nueva (laboratorio: base de datos de ChirpStack).
    En modo demo (SIN_CHIRPSTACK=1, simulador del nodo) no hay cola que vaciar."""
    if not re.fullmatch(r"[0-9a-f]{16}", eui) or os.environ.get("SIN_CHIRPSTACK"): return
    try:
        subprocess.run(["docker", "exec", PG, "psql", "-U", "chirpstack", "-d", "chirpstack", "-c",
                        f"delete from device_queue_item where dev_eui=decode('{eui}','hex')"], capture_output=True, timeout=10)
    except (OSError, subprocess.SubprocessError):
        pass

E = {"bomba": 0, "valvula": 0, "t": None, "flags": 0, "modelo": None, "nivel": None}
LSHH = 90.0   # interruptor de nivel muy alto del tanque (mismo umbral que la alarma de rebose del nodo)
LSLL = 5.0    # interruptor de nivel muy bajo (solo aviso: la bomba la protege el PLC, que no recibe nada de aquí)

def enclavamiento(c, motivo=""):
    """Estado de los interruptores de nivel del tanque. LSHH cierra la válvula de entrada en campo, como un
    enclavamiento cableado junto al tanque: no pasa por la red ni por el ERP."""
    n = E["nivel"]; alto = int(n is not None and n > LSHH)
    if motivo: E["motivo"] = motivo
    elif not alto: E["motivo"] = ""               # el aviso se mantiene mientras el nivel siga alto
    c.publish("planta/tanque/enclavamiento", json.dumps({"lshh": alto, "lsll": int(n is not None and n < LSLL),
              "nivel": None if n is None else round(n, 1), "motivo": E.get("motivo", ""), "t": time.time()}), retain=True)

def cerrar_valvula(c, motivo):
    E["valvula"] = 0
    c.publish("planta/tanque/valvula", "0", retain=True)
    enclavamiento(c, motivo)
    print(time.strftime("%H:%M:%S"), "LSHH:", motivo, flush=True)

def on_connect(c, u, f, rc, *x):
    c.subscribe([("planta/bombeo/bomba", 0), ("planta/tanque/valvula", 0), ("application/+/device/+/event/up", 0)])
    print("conectado a", a.broker, "(bomba, válvula, event/up)", flush=True)

def on_message(c, u, msg):
    if msg.topic == "planta/bombeo/bomba":
        E["bomba"] = 1 if msg.payload.strip() == b"1" else 0
    elif msg.topic == "planta/tanque/valvula":
        pide = 1 if msg.payload.strip() == b"1" else 0
        if pide and E["nivel"] is not None and E["nivel"] > LSHH:     # permisivo: con el tanque lleno no se puede abrir
            cerrar_valvula(c, f"apertura bloqueada: nivel {E['nivel']:.1f} % > {LSHH:.0f} %")
        else:
            E["valvula"] = pide
    elif msg.topic.endswith("/event/up"):
        try:
            p = msg.topic.split("/"); app, eui = p[1], p[3]
            nivel = json.loads(msg.payload).get("object", {}).get("nivel")
        except Exception:
            return
        if nivel is None: return
        ahora = time.time(); dt = min(20.0, ahora - E["t"]) if E["t"] else 0.0; E["t"] = ahora
        flags = E["valvula"] | (E["bomba"] << 1)
        base = float(nivel)                       # el nodo reporta con un ciclo de retraso: se sigue el modelo propio
        if E["flags"] and E["modelo"] is not None:
            base = E["modelo"]                    # en reposo no hay bajadas pendientes y el nodo dice el nivel real
        nuevo = base
        if flags and dt:
            nuevo += (a.entrada * E["valvula"] - a.salida * E["bomba"]) * dt
        nuevo = max(0.0, min(100.0, nuevo)); E["nivel"] = nuevo
        if E["valvula"] and nuevo > LSHH:          # LSHH: cierre automático de V-01 al rebasar el 90 %
            cerrar_valvula(c, f"cierre automático de V-01: nivel {nuevo:.1f} % > {LSHH:.0f} %")
            flags = E["valvula"] | (E["bomba"] << 1)
        else:
            enclavamiento(c)
        c.publish("planta/tanque/proceso", json.dumps({"nivel_nodo": nivel, "nivel_calculado": round(nuevo, 1),
                  "valvula": E["valvula"], "bomba": E["bomba"], "t": ahora}), retain=True)
        if flags or E["flags"]:                    # con todo parado solo se manda una vez (para apagar las banderas)
            dato = struct.pack(">HB", int(round(nuevo * 10)), flags)
            msj = json.dumps({"devEui": eui, "confirmed": False, "fPort": 10, "data": base64.b64encode(dato).decode()})
            # Con envíos confirmados ChirpStack contesta al instante (ACK en RX1) y, si la bajada se encola en ese momento,
            # la manda en RX2, que el nodo ya no escucha. Se encola 3 s después: queda esperando y viaja junto al ACK del
            # SIGUIENTE envío (RX1). Antes se vacía la cola: la pasarela no devuelve TX_ACK y lo ya entregado seguiría pendiente.
            def encolar(c=c, app=app, eui=eui, msj=msj, final=(flags == 0)):
                vaciar_cola(eui); c.publish(f"application/{app}/device/{eui}/command/down", msj)
                if final: threading.Timer(14.0, vaciar_cola, args=(eui,)).start()   # última bajada: tras entregarse, no repetirla
            threading.Timer(3.0, encolar).start()
            print(time.strftime("%H:%M:%S"), f"nodo {nivel} % -> bajada {nuevo:.1f} % (válvula {E['valvula']}, bomba {E['bomba']})", flush=True)
        E["flags"] = flags; E["modelo"] = nuevo

try:
    c = mqtt.Client(mqtt.CallbackAPIVersion.VERSION1)
except AttributeError:
    c = mqtt.Client()
c.on_connect = on_connect; c.on_message = on_message
c.connect(a.broker, a.puerto, 30)
c.loop_forever()
