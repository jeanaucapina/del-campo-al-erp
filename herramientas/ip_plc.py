"""
ip_plc.py · IP del Heltec «planta» (PLC EB-01) en un solo lugar.

El Heltec toma su IP por DHCP del WiFi, así que puede cambiar de un día a otro. La IP vive en
opcua/plc_ip.txt y de ahí la leen:
  * la pasarela opcua-py (relee el archivo cada 5 s: no hay que reiniciar el contenedor);
  * herramientas/mbpoll_py.py;
  * las páginas (gemelo y centro de validación) a través de gemelo3d/config.js.

Uso:
  python herramientas/ip_plc.py                 muestra la IP actual y si responde
  python herramientas/ip_plc.py buscar          busca el Heltec planta en las redes del PC (solo lee /api/estado por HTTP)
  python herramientas/ip_plc.py 192.168.1.80    fija esa IP (comprueba antes que sea el Heltec planta)
  python herramientas/ip_plc.py auto            busca y, si lo encuentra, fija la IP
  python herramientas/ip_plc.py sim             vuelve al simulador plc-sim (modo demo)

La búsqueda solo hace GET http://<ip>/api/estado (puerto 80) y reconoce la respuesta de NUESTRO firmware
(claves p1, marcha, alarma, rpm, red). No abre Modbus ni escribe en ningún equipo.
"""
import concurrent.futures as cf
import ipaddress
import json
import os
import re
import socket
import subprocess
import sys
import urllib.request

AQUI = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))   # raíz del repositorio
ARCHIVO = os.path.join(AQUI, "opcua", "plc_ip.txt")
MODELO = os.path.join(AQUI, "opcua", "modelo.json")
CONFIG_JS = os.path.join(AQUI, "gemelo3d", "config.js")
POR_DEFECTO = "192.168.1.100"
SIMULADOR = "172.28.0.70"   # plc-sim en la red Docker «planta» (modo demo)


def leer():
    try:
        ip = open(ARCHIVO, encoding="utf-8").read().strip()
        ipaddress.IPv4Address(ip)
        return ip
    except Exception:
        return POR_DEFECTO


def es_planta(ip, timeout=1.5):
    """Devuelve el estado (dict) si en esa IP responde NUESTRO Heltec planta; si no, None."""
    try:
        with urllib.request.urlopen("http://%s/api/estado" % ip, timeout=timeout) as r:
            d = json.loads(r.read(400).decode("utf-8", "replace"))
        return d if all(k in d for k in ("p1", "marcha", "alarma", "rpm", "red")) else None
    except Exception:
        return None


def _redes():
    """Redes reales (con su máscara) de las interfaces con puerta de enlace (WiFi/LAN del laboratorio),
    más la /24 de la IP guardada. Una WiFi /21 o /22 se recorre entera.
    Redes más grandes que /20 se recortan a la /22 alrededor del PC."""
    redes = []
    try:
        o = subprocess.run(["powershell", "-NoProfile", "-Command",
                            "Get-NetIPConfiguration | ? { $_.IPv4DefaultGateway -and $_.NetAdapter.Status -eq 'Up' } | "
                            "% { $_.IPv4Address | % { $_.IPAddress + '/' + $_.PrefixLength } }"],
                           capture_output=True, text=True, timeout=15, creationflags=0x08000000).stdout.split()
        for x in o:
            if re.match(r"^\d+\.\d+\.\d+\.\d+/\d+$", x) and not x.startswith(("127.", "169.254.")):
                ip, pl = x.split("/")
                red = ipaddress.ip_network(x, strict=False)
                if red.prefixlen < 20:
                    red = ipaddress.ip_network(ip + "/22", strict=False)
                redes.append(red)
    except Exception:
        pass
    guardada = ipaddress.ip_network(leer() + "/24", strict=False)
    if not any(guardada.subnet_of(r) for r in redes):
        redes.insert(0, guardada)
    return redes


def _puerto80(ip):
    try:
        with socket.create_connection((str(ip), 80), timeout=0.4):
            return str(ip)
    except Exception:
        return None


def buscar(log=print):
    """Recorre las redes /24 del PC y devuelve [(ip, estado)] de los Heltec planta encontrados."""
    encontrados = []
    actual = leer()
    if es_planta(actual):
        log("La IP guardada %s ya responde: es el Heltec planta." % actual)
        return [(actual, es_planta(actual))]
    for red in _redes():
        log("Buscando en %s (puerto 80, /api/estado)..." % red)
        with cf.ThreadPoolExecutor(128) as ex:
            abiertos = [ip for ip in ex.map(_puerto80, red.hosts()) if ip]
        for ip in abiertos:
            d = es_planta(ip)
            if d:
                log("  OK %s -> Heltec planta (P1=%s, marcha=%s, alarma=%s)" % (ip, d["p1"], d["marcha"], d["alarma"]))
                encontrados.append((ip, d))
        if encontrados:
            break
    if not encontrados:
        log("No se encontró el Heltec planta. Mira su IP en la OLED (pantalla «red», botón PRG corto) "
            "y fíjala con: python ip_plc.py <ip>")
    return encontrados


def aplicar(ip, log=print, comprobar=True):
    """Guarda la IP y la propaga. Con comprobar=True exige que en esa IP responda el Heltec planta."""
    ipaddress.IPv4Address(ip)
    if comprobar and not es_planta(ip):
        raise ValueError("En %s no responde el Heltec planta (/api/estado)." % ip)
    anterior = leer()
    with open(ARCHIVO, "w", encoding="utf-8") as f:
        f.write(ip + "\n")
    # modelo del Explorador OPC UA (por si alguien regenera server.py desde el editor)
    try:
        m = open(MODELO, encoding="utf-8").read()
        m2 = re.sub(r'"host":\s*"%s"' % re.escape(anterior), '"host": "%s"' % ip, m)
        if m2 != m:
            open(MODELO, "w", encoding="utf-8").write(m2)
    except Exception as e:
        log("aviso: no se actualizó modelo.json (%s)" % e)
    escribir_config_js(ip)
    log("IP del PLC: %s -> %s. La pasarela OPC UA la toma sola en max. 5 s." % (anterior, ip))
    return ip


CONFIG_TPL = """// Generado por herramientas/ip_plc.py: IP actual del Heltec planta (PLC EB-01). No editar a mano.
// "sim" = simulador del PLC en Docker (plc-sim, http://localhost:8700).
window.PLC_IP = %s;
// Sustituye la IP de referencia en textos y enlaces de la página.
window.addEventListener('DOMContentLoaded', function () {
  var V = '192.168.1.100', N = window.PLC_IP === 'sim' ? 'localhost:8700' : window.PLC_IP; if (!N || N === V) return;
  var w = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT), t;
  while ((t = w.nextNode())) if (t.nodeValue.indexOf(V) >= 0) t.nodeValue = t.nodeValue.split(V).join(N);
  document.querySelectorAll('[href*="' + V + '"],[data-c*="' + V + '"]').forEach(function (e) {
    ['href', 'data-c'].forEach(function (a) { var x = e.getAttribute(a); if (x) e.setAttribute(a, x.split(V).join(N)); });
  });
});
"""


def escribir_config_js(ip=None):
    ip = ip or leer()
    with open(CONFIG_JS, "w", encoding="utf-8", newline="\n") as f:
        f.write(CONFIG_TPL % json.dumps("sim" if ip == SIMULADOR else ip))


if __name__ == "__main__":
    a = sys.argv[1] if len(sys.argv) > 1 else ""
    if a == "sim":                       # volver al simulador (modo demo, sin hardware)
        anterior = leer()
        open(ARCHIVO, "w", encoding="utf-8").write(SIMULADOR + "\n")
        try:
            m = open(MODELO, encoding="utf-8").read()
            open(MODELO, "w", encoding="utf-8").write(re.sub(r'"host":\s*"[0-9.]+"', '"host": "%s"' % SIMULADOR, m))
        except Exception:
            pass
        escribir_config_js(SIMULADOR); print("PLC: %s -> simulador plc-sim (%s)" % (anterior, SIMULADOR)); sys.exit(0)
    if a in ("", "estado"):
        ip = leer(); d = es_planta(ip)
        print("IP guardada: %s · %s" % (ip, "responde el Heltec planta %s" % d if d else "NO responde"))
    elif a == "buscar":
        buscar()
    elif a == "auto":
        r = buscar()
        if len(r) == 1:
            aplicar(r[0][0])
        elif len(r) > 1:
            print("Hay más de uno: elige con python ip_plc.py <ip>")
    else:
        try:
            aplicar(a)
        except ValueError as e:
            print(e); sys.exit(1)
