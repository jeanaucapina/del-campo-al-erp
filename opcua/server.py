"""
opcua-py · servidor OPC UA del laboratorio (asyncua)
GENERADO por el Explorador OPC UA (http://localhost:8600) a partir de opcua/modelo.json.
Si lo edita a mano, el editor lo sobrescribe al guardar: cambie el modelo, no este archivo.
AJUSTE A MANO (PF): Modbus en un hilo con espera de 3 s tras un fallo (un PLC apagado no bloquea OPC UA).
La IP del PLC no va fija; se lee de /app/plc_ip.txt (opcua/plc_ip.txt) cada 5 s,
porque el Heltec toma IP por DHCP. Se cambia con: python ip_plc.py <ip>  (o el lanzador).
"""
import asyncio
import math
import random

from asyncua import Server, ua
from pymodbus.client import ModbusTcpClient


_modbus = {}
_ip = {"v": "172.28.0.70", "t": 0.0}   # plc-sim; con hardware: python herramientas/ip_plc.py <ip>


def ip_plc():
    """IP del PLC desde plc_ip.txt (montado en /app); se relee cada 5 s y cierra la conexión vieja si cambia."""
    import time, ipaddress
    if time.time() - _ip["t"] > 5:
        _ip["t"] = time.time()
        try:
            nueva = open("/app/plc_ip.txt", encoding="utf-8").read().strip()
            ipaddress.IPv4Address(nueva)
            if nueva != _ip["v"]:
                print("IP del PLC: %s -> %s" % (_ip["v"], nueva), flush=True)
                for (h, p), c in list(_modbus.items()):
                    if h != nueva:
                        try: c.close()
                        except Exception: pass
                        _modbus.pop((h, p), None)
                _ip["v"] = nueva
        except Exception:
            pass
    return _ip["v"]


_fallo = {}   # AJUSTE PF: última vez que el PLC no respondió (espera 3 s antes de reintentar)


def leer_modbus(host, puerto, unit, funcion, direccion, escala, bits):
    """Pasarela: lee un registro o bit Modbus TCP y lo entrega como valor OPC UA (None si el esclavo no responde)."""
    import time
    if time.time() - _fallo.get((host, puerto), 0) < 3:
        return None
    c = _modbus.get((host, puerto))
    if c is None or not c.connected:
        c = ModbusTcpClient(host, port=puerto, timeout=1, retries=0)
        if not c.connect():
            _fallo[(host, puerto)] = time.time()
            return None
        _modbus[(host, puerto)] = c
    try:
        r = getattr(c, funcion)(direccion, count=1, device_id=unit)
    except Exception:
        _fallo[(host, puerto)] = time.time()
        c.close()
        raise
    if r.isError():
        return None
    return bool(r.bits[0]) if bits else r.registers[0] * escala

_ultimo = {}


async def pasarela(var, tipo, host, puerto, unit, funcion, direccion):
    """Lee el registro; si falla, deja el ultimo valor con BadNoCommunication y la marca de origen vieja."""
    import datetime
    clave = (host, puerto, direccion)
    try:
        # AJUSTE PF: en un hilo, para que un PLC apagado no bloquee el servidor OPC UA
        v = await asyncio.to_thread(leer_modbus, host, puerto, unit, funcion, direccion, 1, False)
    except Exception:
        v = None
    if v is not None:
        ahora = datetime.datetime.now(datetime.timezone.utc)
        _ultimo[clave] = (round(v), ahora)
        await var.write_value(ua.DataValue(ua.Variant(round(v), tipo), ua.StatusCode(ua.StatusCodes.Good), SourceTimestamp=ahora))
    else:
        val, ts = _ultimo.get(clave, (0, datetime.datetime.now(datetime.timezone.utc)))
        _ultimo[clave] = (val, ts)
        await var.write_value(ua.DataValue(ua.Variant(val, tipo), ua.StatusCode(ua.StatusCodes.BadNoCommunication), SourceTimestamp=ts))


async def main():
    srv = Server()
    await srv.init()
    srv.set_endpoint('opc.tcp://0.0.0.0:4840/lab/')
    srv.set_server_name('Lab OPC UA Python')
    await srv.set_application_uri('urn:ot-lab:opcua-py')   # debe coincidir con el certificado del servidor
    ns = await srv.register_namespace('http://lab.local')   # índice 2: el primero tras los de la norma
    objetos = srv.nodes.objects   # carpeta Objects (ns=0;i=85)

    # ── Bombeo ──────────────────────────────────────────────────────
    bombeo = await objetos.add_object(f"ns={ns};s=Bombeo", f"{ns}:Bombeo")
    bombeo_presion = await bombeo.add_variable(f"ns={ns};s=Bombeo.Presion", f"{ns}:Presion", 0, ua.VariantType.UInt16)
    await bombeo_presion.add_property(f"ns={ns};s=Bombeo.Presion.EURange", "EURange", ua.Range(Low=0, High=1023))   # rango de ingeniería
    bombeo_bomba_marcha = await bombeo.add_variable(f"ns={ns};s=Bombeo.BombaMarcha", f"{ns}:BombaMarcha", 0, ua.VariantType.UInt16)
    bombeo_bomba = await bombeo.add_variable(f"ns={ns};s=Bombeo.Bomba", f"{ns}:Bomba", 0, ua.VariantType.UInt16)
    bombeo_alarma = await bombeo.add_variable(f"ns={ns};s=Bombeo.Alarma", f"{ns}:Alarma", 0, ua.VariantType.UInt16)

    t = 0.0   # segundos desde el arranque
    async with srv:
        while True:
            # simulación y pasarela: un valor nuevo cada 1000 ms
            await pasarela(bombeo_presion, ua.VariantType.UInt16, ip_plc(), 502, 1, 'read_holding_registers', 0)
            await pasarela(bombeo_bomba_marcha, ua.VariantType.UInt16, ip_plc(), 502, 1, 'read_holding_registers', 1)
            await pasarela(bombeo_bomba, ua.VariantType.UInt16, ip_plc(), 502, 1, 'read_holding_registers', 4)
            await pasarela(bombeo_alarma, ua.VariantType.UInt16, ip_plc(), 502, 1, 'read_holding_registers', 5)
            await asyncio.sleep(1)
            t += 1


asyncio.run(main())
