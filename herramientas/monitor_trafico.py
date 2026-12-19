"""Monitor de tramas Modbus TCP para la animacion de paquetes (gemelo3d/flujo.html).

Escucha con tcpdump DENTRO del espacio de red del contenedor opcua-py (no hace falta Npcap
ni administrador), decodifica cada trama Modbus TCP y la publica en tab-broker:

  planta/trafico/modbus  {"dir":"req"|"resp","tid":..,"unit":..,"fc":3,"fn":"Read Holding Registers",
                          "addr":0,"qty":1,"vals":[415],"hex":"0659 0000 0006 01 03 0000 0001", ...}

Uso: python monitor_trafico.py      (requiere Docker con el contenedor opcua-py y tab-broker)
"""
import json, re, subprocess, time
import paho.mqtt.client as mqtt

FN = {1: "Read Coils", 2: "Read Discrete Inputs", 3: "Read Holding Registers", 4: "Read Input Registers",
      5: "Write Single Coil", 6: "Write Single Register", 15: "Write Multiple Coils", 16: "Write Multiple Registers"}
EXC = {1: "funcion ilegal", 2: "direccion ilegal", 3: "valor ilegal", 4: "fallo del esclavo"}
pend = {}                     # tid -> (fc, addr, qty) de la peticion, para anotar la respuesta

cl = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id="monitor-trafico")
cl.connect("localhost", 1883); cl.loop_start()

R_HDR = re.compile(r"^\S+ \S+\s+(In|Out)\s+IP (\S+)\.(\d+) > (\S+)\.(\d+):")


def decodificar(cab, datos):
    m = R_HDR.match(cab)
    if not m:
        return
    b = bytes.fromhex(datos)
    ihl = (b[0] & 0x0F) * 4
    tcp = b[ihl:]
    off = (tcp[12] >> 4) * 4
    adu = tcp[off:]
    if len(adu) < 8:
        return
    tid = int.from_bytes(adu[0:2], "big"); unit = adu[6]; fc = adu[7]; pdu = adu[8:]
    resp = m[3] == "502"                                          # sale del puerto 502 = respuesta del esclavo
    o = {"t": time.time(), "dir": "resp" if resp else "req", "src": f"{m[2]}:{m[3]}", "dst": f"{m[4]}:{m[5]}",
         "tid": tid, "unit": unit, "fc": fc & 0x7F, "fn": FN.get(fc & 0x7F, f"FC{fc & 0x7F}"),
         "hex": " ".join([adu[0:2].hex(), adu[2:4].hex(), adu[4:6].hex(), f"{unit:02x}", f"{fc:02x}", pdu.hex()])}
    if fc & 0x80:                                                 # excepcion: FC + 0x80 y codigo
        o["excepcion"] = EXC.get(pdu[0] if pdu else 0, "?")
    elif not resp and fc in (1, 2, 3, 4) and len(pdu) >= 4:
        o["addr"] = int.from_bytes(pdu[0:2], "big"); o["qty"] = int.from_bytes(pdu[2:4], "big"); pend[tid] = (fc, o["addr"], o["qty"])
    elif not resp and fc in (5, 6) and len(pdu) >= 4:
        o["addr"] = int.from_bytes(pdu[0:2], "big"); o["vals"] = [int.from_bytes(pdu[2:4], "big")]; pend[tid] = (fc, o["addr"], 1)
    elif resp and fc in (3, 4) and pdu:
        n = pdu[0]; o["vals"] = [int.from_bytes(pdu[1 + 2 * i:3 + 2 * i], "big") for i in range(n // 2)]
        if tid in pend: o["addr"] = pend.pop(tid)[1]
    elif resp and fc in (1, 2) and pdu:
        o["vals"] = list(pdu[1:1 + pdu[0]])
        if tid in pend: o["addr"] = pend.pop(tid)[1]
    elif resp and fc in (5, 6) and len(pdu) >= 4:
        o["addr"] = int.from_bytes(pdu[0:2], "big"); o["vals"] = [int.from_bytes(pdu[2:4], "big")]; pend.pop(tid, None)
    cl.publish("planta/trafico/modbus", json.dumps(o))


def main():
    cmd = ["docker", "run", "--rm", "--net", "container:opcua-py", "alpine", "sh", "-c",
           "apk add -q tcpdump >/dev/null 2>&1 && tcpdump -l -nn -x -i any 'tcp port 502 and tcp[tcpflags] & tcp-push != 0'"]
    print("monitor de tramas Modbus -> planta/trafico/modbus")
    while True:
        p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, bufsize=1)
        cab, hexa = None, []
        for linea in p.stdout:
            if linea.startswith("\t0x"):
                hexa.append("".join(linea.split(":", 1)[1].split()))
            else:
                if cab and hexa:
                    try: decodificar(cab, "".join(hexa))
                    except Exception as ex: print("trama no decodificada:", ex)
                cab, hexa = linea.strip(), []
        time.sleep(3)                                             # si el contenedor se reinicia, vuelve a empezar


main()
