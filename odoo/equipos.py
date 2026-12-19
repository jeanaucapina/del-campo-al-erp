# Se ejecuta dentro de «odoo shell» (init.sh): crea los equipos si no existen, en orden (B-101 = id 1, TR-01 = id 2).
Eq = env["maintenance.equipment"]
for nombre in ("B-101 Bomba de impulsion", "TR-01 Tanque de reserva"):
    e = Eq.search([("name", "=", nombre)], limit=1) or Eq.create({"name": nombre})
    print(nombre, "-> id", e.id)
env.cr.commit()
