"""Comprueba la base «banco», la app Mantenimiento y los equipos B-101 y TR-01, y guarda sus id en equipos.json.
Uso (con Odoo arriba): python odoo/preparar_odoo.py   (si los id cambian, regenera los flujos de Node-RED)."""
import json, os
from odoo_rpc import login, ek, rpc
uid = login(); print("uid", uid, "| version", rpc("common", "version")["server_version"])
print("Mantenimiento:", ek(uid, "ir.module.module", "search_read", [["name", "=", "maintenance"]], fields=["state"]))
ids = {}
for cod, nombre in (("B-101", "B-101 Bomba de impulsion"), ("TR-01", "TR-01 Tanque de reserva")):
    f = ek(uid, "maintenance.equipment", "search", [["name", "=", nombre]])
    r = f[0] if f else ek(uid, "maintenance.equipment", "create", [{"name": nombre}])
    ids[cod] = r[0] if isinstance(r, list) else r
    print(cod, "-> id", ids[cod])
print("etapas:", ek(uid, "maintenance.stage", "search_read", [], fields=["name", "done", "sequence"]))
json.dump(ids, open(os.path.join(os.path.dirname(__file__), "equipos.json"), "w"))
