#!/bin/bash
# Prepara Odoo una sola vez (servicio odoo-init de docker-compose.yml):
#   1) crea la base «banco» con la app Mantenimiento (sin datos de demostración);
#   2) crea los equipos B-101 (bomba) y TR-01 (tanque), que Node-RED usa como equipment_id 1 y 2.
# Es idempotente: si la base ya existe, solo comprueba los equipos.
set -e
DB="${ODOO_DB:-banco}"
ARGS="--db_host=${HOST:-odoo-db} --db_user=${USER:-odoo} --db_password=${PASSWORD:-odoo}"
until pg_isready -h "${HOST:-odoo-db}" -U "${USER:-odoo}" -q; do echo "esperando a postgres..."; sleep 2; done
if ! PGPASSWORD="${PASSWORD:-odoo}" psql -h "${HOST:-odoo-db}" -U "${USER:-odoo}" -d postgres -tAc \
     "select 1 from pg_database where datname='$DB'" | grep -q 1; then
  echo "Creando la base $DB con Mantenimiento (tarda 1-2 min)..."
  odoo $ARGS -d "$DB" -i maintenance --without-demo=all --stop-after-init
fi
odoo shell $ARGS -d "$DB" --no-http < /init/equipos.py
echo "Odoo listo: http://localhost:8069  (usuario admin / clave admin)"
