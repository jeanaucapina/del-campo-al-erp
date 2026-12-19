#!/usr/bin/env python3
# Relay UDP entre el gateway Microchip (firmware 1.0.4) y chirpstack-gateway-bridge.
# El firmware envia "stat.time" en ISO 8601 ("2011-01-01T06:01:05Z", con el reloj sin ajustar) y el
# bridge espera el formato de Semtech ("2006-01-02 15:04:05 GMT"): sin esta correccion descarta
# todos los paquetes de estadisticas y ChirpStack nunca ve el gateway en linea.
# Solo se reescribe el campo stat.time (con la hora real del PC); el resto pasa sin cambios.
import json
import os
import socket
import threading
import time

BRIDGE = (os.environ.get("BRIDGE_HOST", "chirpstack-gateway-bridge"), int(os.environ.get("BRIDGE_PORT", "1700")))
PUSH_DATA = 0x00

srv = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
srv.bind(("0.0.0.0", 1700))
upstream = {}  # direccion del gateway -> socket hacia el bridge
lock = threading.Lock()


def bajada(addr, sock):
    while True:
        data, _ = sock.recvfrom(4096)
        srv.sendto(data, addr)


def corregir(data):
    if len(data) > 12 and data[3] == PUSH_DATA:
        try:
            obj = json.loads(data[12:].decode("utf8"))
            if "stat" in obj and "time" in obj["stat"]:
                obj["stat"]["time"] = time.strftime("%Y-%m-%d %H:%M:%S GMT", time.gmtime())
                return data[:12] + json.dumps(obj, separators=(",", ":")).encode("utf8")
        except (ValueError, UnicodeDecodeError):
            pass
    return data


while True:
    data, addr = srv.recvfrom(4096)
    with lock:
        if addr not in upstream:
            s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            upstream[addr] = s
            threading.Thread(target=bajada, args=(addr, s), daemon=True).start()
        sock = upstream[addr]
    sock.sendto(corregir(data), BRIDGE)
