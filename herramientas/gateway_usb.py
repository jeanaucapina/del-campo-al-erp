"""Lee la configuracion del gateway Microchip (firmware 1.0.4) por su USB, SOLO LECTURA.

El gateway no tiene pagina web ni servicios TCP (se escanearon los puertos 1-10000: todos cerrados);
solo envia UDP 1700. Su configuracion se ve y se cambia por el puerto serie USB (57600 baudios) con
comandos "sys get <x>" / "sys set <x>". Este modulo envia UNICAMENTE "sys get" de una lista fija:
no puede cambiar nada (la configuracion se hizo con
Proyecto_PF_LoRaWAN/proyecto_lora/01_Gateway_Microchip/configurar_gateway.py).

  python gateway_usb.py            -> imprime la configuracion
  lanzador.py: GET /api/gateway/config  (lo usa gemelo3d/gateway_conf.html)
"""
import json, threading, time

CAMPOS = [  # (comando, etiqueta, explicacion)
    ("build", "Firmware compilado", "fecha de compilacion del firmware 1.0.4"),
    ("gwid", "Gateway ID (EUI-64)", "derivado de la MAC d8:80:39:34:e6:3a con FFFE en medio; es el ID registrado en ChirpStack"),
    ("ifmode", "Modo de IP", "static = IP fija (dhcp = la pide al router)"),
    ("ifip", "IP del gateway", "su direccion en la red fisica del banco"),
    ("ifmsk", "Mascara", "255.255.255.0 = red /24"),
    ("ifgw", "Puerta de enlace", "el PC (adaptador Ethernet, 192.168.10.1)"),
    ("svip", "Servidor (packet forwarder)", "a donde manda los paquetes LoRa: el PC con gw-relay y gateway-bridge"),
    ("svup", "Puerto de subida", "UDP: PUSH_DATA (tramas oidas y estadisticas)"),
    ("svdn", "Puerto de bajada", "UDP: PULL_DATA / PULL_RESP (bajadas que debe transmitir)"),
    ("heart", "Latido (s)", "cada cuanto envia PULL_DATA para mantener abierto el camino de bajada"),
    ("stat", "Estadisticas (s)", "cada cuanto envia el bloque stat (rx, rx_ok, tx...)"),
    ("sync", "Palabra de sincronia", "0x34 = LoRaWAN publico (0x12 seria red privada)"),
]
_cache = {"t": 0.0, "d": None}
_lock = threading.Lock()


def puerto():
    """COM del gateway: el dispositivo USB de Microchip (VID 04D8)."""
    from serial.tools import list_ports
    for p in list_ports.comports():
        if p.vid == 0x04D8:
            return p.device
    return None


def leer(max_edad=60):
    with _lock:
        if _cache["d"] and time.time() - _cache["t"] < max_edad:
            return _cache["d"]
        com = puerto()
        d = {"ok": False, "com": com, "t": time.time(), "campos": []}
        if not com:
            d["msg"] = "No se ve el USB del gateway (VID 04D8). Conecte el cable USB del gateway al PC."
            return d
        import serial
        try:
            s = serial.Serial(com, 57600, timeout=1.0)
        except Exception as e:
            d["msg"] = "No se pudo abrir %s (¿otro programa lo usa?): %s" % (com, e)
            return d
        try:
            for c, et, ex in CAMPOS:
                s.reset_input_buffer()
                s.write(("sys get %s\r\n" % c).encode())   # SOLO lectura
                v = s.read_until(b"\n", 300).decode("utf8", "replace").strip()   # la respuesta acaba en \r\n
                d["campos"].append({"cmd": "sys get " + c, "k": c, "etiqueta": et, "valor": v, "nota": ex})
        finally:
            s.close()
        d["ok"] = any(x["valor"] for x in d["campos"])
        _cache.update(t=time.time(), d=d)
        return d


if __name__ == "__main__":
    r = leer()
    print(json.dumps(r, ensure_ascii=True, indent=1) if not r["ok"] else
          "\n".join("%-28s %-22s (%s)" % (x["etiqueta"], x["valor"], x["cmd"]) for x in r["campos"]))
