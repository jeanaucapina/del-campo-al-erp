"""Sustituto mínimo de mbpoll (no está instalado en el PC): Modbus TCP crudo, sin librerías.
  python herramientas/mbpoll_py.py   -> lee HR0..HR5 (FC03, base cero) cada 1 s; Ctrl+C para salir
  python mbpoll_py.py --escribir 4 1  -> FC06: escribe 1 en HR4 (orden de la bomba) y vuelve a leer
  python mbpoll_py.py --ip 192.168.10.11  (Controllino del banco físico)
Imprime la trama enviada y recibida en hexadecimal, para explicar el MBAP en la defensa.
"""
import argparse, socket, struct, time
from ip_plc import leer as ip_plc, SIMULADOR   # IP del Heltec planta (opcua/plc_ip.txt)

ap = argparse.ArgumentParser()
ap.add_argument("--ip", default=ip_plc())
ap.add_argument("--puerto", type=int, default=None, help="502; con el simulador, 5025 en localhost")
ap.add_argument("--unidad", type=int, default=1)
ap.add_argument("--escribir", nargs=2, type=int, metavar=("REG", "VALOR"))
ap.add_argument("--veces", type=int, default=0, help="0 = sin fin")
a = ap.parse_args()
if a.ip == SIMULADOR:                      # modo demo: plc-sim publica su 502 en el 5025 del PC
    a.ip, a.puerto = "127.0.0.1", a.puerto or 5025
a.puerto = a.puerto or 502
tid = 0

def trans(s, pdu):
    global tid
    tid = (tid + 1) & 0xFFFF
    adu = struct.pack(">HHHB", tid, 0, len(pdu) + 1, a.unidad) + pdu
    s.sendall(adu); r = s.recv(260)
    print(f"  > {adu.hex(' ')}\n  < {r.hex(' ')}")
    if r[7] & 0x80:
        raise RuntimeError(f"excepción Modbus: función 0x{r[7]:02X}, código {r[8]}")
    return r

with socket.create_connection((a.ip, a.puerto), timeout=3) as s:
    if a.escribir:
        reg, val = a.escribir
        trans(s, struct.pack(">BHH", 6, reg, val))
        print(f"FC06 HR{reg} = {val}: OK")
    n = 0
    while True:
        r = trans(s, struct.pack(">BHH", 3, 0, 6))
        v = struct.unpack(">6H", r[9:21])
        print(time.strftime("%H:%M:%S"), "  ".join(f"HR{i}={x}" for i, x in enumerate(v)),
              f"| presión {v[0]*10/1023:.1f} bar, marcha {v[1]}, orden {v[4]}, alarma {v[5]}")
        n += 1
        if (a.veces and n >= a.veces) or a.escribir:
            break
        time.sleep(1)
