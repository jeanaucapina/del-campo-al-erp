<div align="center">

# 🏭 Del campo al ERP

**Una planta de agua de proceso que sube, nivel a nivel, de un sensor a una orden de mantenimiento.**
Modbus TCP · OPC UA · LoRaWAN · MQTT · Node-RED · Odoo, ordenados sobre la pirámide CIM (ISA-95 / IEC 62264).

[![Docker](https://img.shields.io/badge/Docker-compose-2496ED?logo=docker&logoColor=white)](docker-compose.yml)
[![Node-RED](https://img.shields.io/badge/Node--RED-5-8F0000?logo=nodered&logoColor=white)](nodered/)
[![OPC UA](https://img.shields.io/badge/OPC%20UA-asyncua-0A66C2)](opcua/)
[![LoRaWAN](https://img.shields.io/badge/LoRaWAN-US915%20·%20ChirpStack%20v4-00A99D)](chirpstack/)
[![Odoo](https://img.shields.io/badge/Odoo-17%20Mantenimiento-714B67?logo=odoo&logoColor=white)](odoo/)
[![Licencia: MIT](https://img.shields.io/badge/licencia-MIT-yellow.svg)](LICENSE)

<img src="docs/img/gemelo.png" alt="Gemelo 3D de la planta con las variables de proceso en vivo" width="900">

</div>

---

## ✨ Qué es

Una planta pequeña con dos equipos y **dos caminos de datos** muy distintos que terminan en el mismo ERP:

| Equipo | Qué es | Cómo sube el dato |
|---|---|---|
| **EB-01 · Bomba B-101** | Estación de bombeo con un PLC (presión P1, marcha, protección por sobrepresión) | **cableado**: Modbus TCP → pasarela OPC UA → Node-RED |
| **TR-01 · Tanque de reserva** | Tanque lejano con un nodo de radio (nivel y temperatura) | **por radio**: LoRaWAN → gateway → ChirpStack → MQTT → Node-RED |

Node-RED vigila los dos caminos, dibuja el tablero y aplica dos reglas de negocio. Si una alarma
**se sostiene**, abre **una sola** solicitud de mantenimiento en **Odoo**, sin duplicados. Un **gemelo 3D** en el
navegador muestra todo en tiempo real y permite operar la planta.

> **Puedes probarlo sin hardware.** En el **modo demo**, el PLC y el nodo LoRaWAN están simulados con la
> misma lógica y las mismas tramas que el firmware real. Con un solo `docker compose up` tienes la cadena
> completa funcionando.

## 🧭 Arquitectura

```mermaid
flowchart BT
  subgraph N0["N0 · Campo"]
    P1(["Presión P1"]) ~~~ LT(["Nivel / Temperatura"]) ~~~ V01(["Válvula V-01"])
  end
  subgraph N1["N1 · Control (ms)"]
    PLC["PLC EB-01<br/>Heltec V3 · o plc-sim<br/>Modbus TCP :502"]
    NODO["Nodo TR-01<br/>Heltec V3 LoRa · o sim-nodo"]
  end
  subgraph N2["N2 · Supervisión (s)"]
    UA["opcua-py<br/>OPC UA :4840"]
    CS["ChirpStack v4<br/>+ gateway"]
    MQ[("tab-broker<br/>MQTT :1883 / ws :9001")]
    TAB["Tablero Node-RED<br/>/ui"]
    GEM["Gemelo 3D<br/>:8800"]
  end
  subgraph N3["N3 · Gestión / MES (min)"]
    GES["Node-RED «Gestión»<br/>reglas R1 · R2 · anti-duplicado"]
  end
  subgraph N4["N4 · ERP (h–días)"]
    ODOO["Odoo 17<br/>Mantenimiento"]
  end
  P1 --> PLC
  LT --> NODO
  PLC -- "Modbus TCP FC03" --> UA
  UA -- "suscripción OPC UA" --> TAB
  NODO -. "LoRaWAN 915 MHz" .-> CS
  CS -- "application/…/event/up (JSON)" --> MQ
  MQ --> TAB
  TAB -- "planta/#" --> MQ
  MQ <--> GEM
  TAB --> GES
  GES -- "JSON-RPC execute_kw" --> ODOO
  ODOO -- "solicitudes abiertas" --> GES
```

La frontera **OT / IT** está entre N3 y N4. El PLC se protege solo (P1 > 818 para la bomba) aunque se
caiga todo lo de arriba. Odoo nunca habla con el campo; solo recibe hechos ya filtrados por Node-RED.

## 🚀 Inicio rápido (modo demo, sin hardware)

**Requisitos:** [Docker Desktop](https://www.docker.com/products/docker-desktop/) (Windows, macOS o Linux)
y unos 4 GB de RAM libres.

```bash
git clone https://github.com/jeanaucapina/del-campo-al-erp.git
cd del-campo-al-erp
docker compose up -d --build
```

La primera vez tarda unos minutos: descarga las imágenes y Odoo crea su base `banco` con la app
Mantenimiento y los equipos B-101 y TR-01. Cuando `docker compose ps` muestre todo `Up`, abre:

| | Dirección | Para qué |
|---|---|---|
| 🧊 **Gemelo 3D** | <http://localhost:8800> | la planta en 3D, variables en vivo y mandos |
| 🛰️ **Centro de validación** | <http://localhost:8800/panel.html> | la pirámide CIM animada con cada trama |
| 📊 **Tablero** | <http://localhost:1880/ui> | dashboard de Node-RED (presión, nivel, antigüedad del dato) |
| 🔧 **Node-RED (editor)** | <http://localhost:1880> | los flujos «Supervisión» y «Gestión» |
| 🗂️ **Odoo** | <http://localhost:8069> | Mantenimiento → Solicitudes · usuario `admin`, clave `admin` |
| 🎛️ **PLC simulado** | <http://localhost:8700> | mover P1, marcha / paro / rearme, «desconectar el cable» |
| 💧 **Tanque TR-01** | <http://localhost:8800/tanque.html> | nivel, temperatura y válvula V-01 |
| 📡 **Tramas** | <http://localhost:8800/flujo.html> | cada mensaje viajando por la red |
| 🔌 **OPC UA** | `opc.tcp://localhost:4840/lab/` | con [UaExpert](https://www.unified-automation.com/products/development-tools/uaexpert.html): `ns=2;s=Bombeo.*` |

Para apagar: `docker compose down`. Para borrar también los datos de Odoo, añade `-v`.

## 🎮 Prueba guiada (5 minutos)

1. **El dato de la bomba sube.** En el gemelo (panel *Mandos*) o en el PLC simulado, mueve **P1**. Cambia en el
   tablero, en el gemelo y en UaExpert (`Bombeo.Presion`, calidad **Good**).
2. **La bomba vacía el tanque.** Pulsa **I16 Marcha**. `proceso-tanque` calcula el nivel nuevo y se lo manda
   al nodo como **bajada LoRaWAN** (fPort 10). El nivel baja unos 0,8 %/s. Abre la válvula **V-01** para llenarlo.
3. **Regla R1 (cableado).** Sube P1 por encima de **818** (8 bar). El PLC para la bomba y enclava la alarma.
   Si sigue así **más de 10 s**, Node-RED crea en Odoo *«B-101 · R1 sobrepresión…»*. Repite la alarma y verás que
   **no se duplica** mientras esa solicitud siga abierta.
4. **Regla R2 (radio).** Fuerza una temperatura fuera de rango en el nodo simulado:
   ```bash
   docker exec tab-broker mosquitto_pub -t demo/tanque/temperatura -m 35    # «auto» para volver
   ```
   Con el siguiente ascendente aparece *«TR-01 · R2 alarma de temperatura…»* en Odoo. Llenar el tanque por
   encima del 90 % también dispara R2, y el enclavamiento **LSHH** cierra V-01.
5. **Fallo provocado.** En el PLC simulado pulsa **Desconectar cable**. A los ~10 s el tablero marca
   **SIN DATOS**, OPC UA pasa a `BadNoCommunication` y Odoo **no** recibe nada: un dato viejo no es una alarma.
6. **Cerrar el ciclo.** En Odoo, arrastra la solicitud a **Repaired**. A partir de ahí, una alarma nueva vuelve a
   abrir otra.

Con el rearme (**I18** y P1 < 716) la alarma se libera.

## 🖼️ Capturas

| Centro de validación | Tablero Node-RED |
|---|---|
| <img src="docs/img/panel.png" alt="Centro de validación con la pirámide CIM" width="440"> | <img src="docs/img/tablero.png" alt="Tablero de Node-RED" width="440"> |
| **Odoo · solicitudes creadas por R1 y R2** | **Tanque TR-01** |
| <img src="docs/img/odoo.png" alt="Solicitudes de mantenimiento en Odoo" width="440"> | <img src="docs/img/tanque.png" alt="Página del tanque" width="440"> |
| **Flujos de Node-RED** | **Tramas en vivo** |
| <img src="docs/img/nodered.png" alt="Editor de Node-RED" width="440"> | <img src="docs/img/flujo.png" alt="Tramas por la red" width="440"> |

## 🔬 Cómo funciona, nivel por nivel

<details open>
<summary><b>N1 · PLC de bombeo: mapa Modbus</b></summary>

Holding registers, unidad 1 (lectura FC03; escritura FC06 solo en HR4):

| Registro | Significado | | Registro | Significado |
|---|---|---|---|---|
| HR0 | presión P1 (0–1023 cuentas = 0–10 bar) | | HR4 | **orden de la bomba** (escribible) |
| HR1 | bomba en marcha | | HR5 | alarma (baliza) |
| HR2 / HR3 | contadores de peticiones / respuestas | | HR6 / HR7 | rpm / temperatura del motor (×10 °C) |

La lógica corre **en cada ciclo**, haya o no cliente. Si P1 > 818, enclava la alarma y para la bomba. La
alarma solo se libera con rearme **y** P1 < 716. La protección prevalece sobre cualquier orden de la red. Pruébalo con
`python herramientas/mbpoll_py.py --veces 1`: imprime la trama MBAP en hexadecimal.
</details>

<details>
<summary><b>N2 · Pasarela OPC UA</b></summary>

`opcua/server.py` (asyncua) es el **único cliente Modbus** del sistema. Lee HR0, HR1, HR4 y HR5 cada 1 s y los
publica con nombre, tipo y calidad:

| NodeId | Tipo | Registro |
|---|---|---|
| `ns=2;s=Bombeo.Presion` | UInt16 (EURange 0–1023) | HR0 |
| `ns=2;s=Bombeo.BombaMarcha` | UInt16 | HR1 |
| `ns=2;s=Bombeo.Bomba` | UInt16 | HR4 |
| `ns=2;s=Bombeo.Alarma` | UInt16 | HR5 |

Si el PLC no responde, conserva el último valor con `BadNoCommunication` y la marca de tiempo **de origen** vieja. La IP
del PLC se lee de `opcua/plc_ip.txt` cada 5 s, así que cambiarla no exige reiniciar nada.
</details>

<details>
<summary><b>N1/N2 · LoRaWAN: trama del nodo TR-01</b></summary>

US915 sub-banda 1, OTAA, clase A, ascendentes confirmados en fPort 2 (10 bytes, big-endian):

```
[0] VER(b7-b4)=1 | ALM_T(b3) | ALM_N(b2)   [1..2] temperatura ×10   [3..4] nivel ×10
[5..8] segundos desde el arranque del nodo  [9] número de experimento
```

`chirpstack/decoder_chirpstack.js` la convierte en `{temperatura, nivel, alarma_temp, alarma_nivel, ts_nodo, …}`.
La bajada de proceso (fPort 10, 3 bytes) lleva el nivel ×10 y las banderas válvula/bomba. No es una orden de
control: solo reproduce en el nodo el efecto físico del agua.
</details>

<details>
<summary><b>N2 · Tópicos MQTT</b></summary>

| Tópico | Publica | Contenido |
|---|---|---|
| `application/<app>/device/<eui>/event/up` | ChirpStack (o `sim-nodo`) | ascendente decodificado (JSON) |
| `application/<app>/device/<eui>/command/down` | `proceso-tanque` | bajada de proceso fPort 10 |
| `planta/bombeo/{presion,bomba,alarma}` | Node-RED | valores del PLC vía OPC UA |
| `planta/lorawan/{nivel,temperatura,alarma,calidad}` | Node-RED | valores del tanque |
| `planta/tanque/{valvula,proceso,enclavamiento}` | gemelo / `proceso-tanque` | válvula V-01, nivel calculado, LSHH |
| `planta/erp/{abiertas,solicitud}` | Node-RED | solicitudes abiertas en Odoo y la última creada |
| `planta/gateway/*`, `planta/trafico/modbus` | `herramientas/monitor_*.py` | solo con hardware |
| `demo/tanque/temperatura` | tú | fuerza la temperatura del nodo simulado (`auto` para soltar) |
</details>

<details>
<summary><b>N3 → N4 · Reglas de Gestión y Odoo</b></summary>

- **R1 (EB-01):** `Bombeo.Alarma = 1` sostenida **> 10 s**. Se evalúa cada 1 s y se consulta a Odoo como máximo cada 5 s.
- **R2 (TR-01):** cada ascendente con `alarma_temp` (fuera de 5–30 °C) o `alarma_nivel` (fuera de 20–90 %).
- **Anti-duplicado:** antes de crear, `search_count` sobre `maintenance.request` con
  `[equipment_id, stage_id.done = False]`. Si ya hay una abierta, no se crea otra.
- Todo por **JSON-RPC** (`/jsonrpc`, `execute_kw`), el mismo contrato que `odoo/odoo_rpc.py`.
- **Vigilancia «sin datos»:** la antigüedad se mide con la marca **de origen**. Así se distingue «el valor no cambia»
  de «el PLC no responde» (límite de 10 s en bombeo y 30 s en el tanque).

Los flujos se generan con `python nodered/generar_flujos.py` → `nodered/data/flows.json`.
</details>

## 🔧 Con hardware real

<details>
<summary><b>Material y pasos</b></summary>

**Material:** 2 × Heltec WiFi LoRa 32 V3 (ESP32-S3 + SX1262), un gateway LoRaWAN US915 con packet forwarder
UDP (probado con el Microchip LoRa Gateway, firmware 1.0.4) y sus antenas.

1. **PLC (Heltec «planta»).** Copia `firmware/Planta_Heltec_V3/credenciales_wifi.h.ejemplo` a `credenciales_wifi.h`
   con tus redes (hasta 3, en orden de preferencia). Compílalo con Arduino IDE, placa *Heltec WiFi LoRa 32(V3)*
   y las librerías *Adafruit SSD1306* y *GFX*. Si no encuentra red, levanta el punto de acceso `EB01-Heltec`
   (192.168.4.1).
2. **Nodo (Heltec «tanque»).** Copia `credenciales.h.ejemplo` a `credenciales.h` con el DevEUI y la AppKey de tu
   dispositivo, y compílalo con *RadioLib ≥ 7*.
3. **ChirpStack.** Antes de nada, cambia `secret` en `chirpstack/configuration/chirpstack/chirpstack.toml`
   (`openssl rand -base64 32`). Luego:
   ```bash
   docker compose --profile lorawan up -d --build
   docker compose stop sim-nodo           # el nodo real sustituye al simulado
   ```
   En <http://localhost:8089> (admin/admin, cámbiala) crea un perfil **US915 sub-banda 1, OTAA, clase A** con el
   codec `chirpstack/decoder_chirpstack.js`, la aplicación, el dispositivo y el gateway. Apunta el gateway a la IP
   del PC, puerto **UDP 1700**.
4. **Apunta la pasarela al PLC real:**
   ```bash
   python herramientas/ip_plc.py auto      # lo busca en tu red (solo lee http://<ip>/api/estado)
   python herramientas/ip_plc.py sim       # vuelve al simulador
   ```
   Recarga el gemelo con Ctrl + F5.
</details>

<details>
<summary><b>Herramientas (<code>herramientas/</code>)</b></summary>

Requieren Python 3.10+ y `pip install paho-mqtt pyserial`.

| Script | Para qué |
|---|---|
| `ip_plc.py` | busca el PLC por la red y propaga su IP (OPC UA, gemelo, mbpoll) |
| `mbpoll_py.py` | cliente Modbus TCP mínimo que muestra cada trama MBAP (`--escribir 4 1` = FC06 marcha) |
| `monitor_trafico.py` | captura el Modbus entre opcua-py y el PLC y lo publica en `planta/trafico/modbus` |
| `monitor_gateway.py` | decodifica los paquetes del gateway (`DEV_EUI=<tu nodo>`) → `planta/gateway/*` |
| `gateway_usb.py` | lee la configuración del gateway Microchip por USB (solo `sys get`) |
| `puente_tanque.py` | monitor serie del nodo por USB (mantenimiento) |
| `medir_latencia.py`, `medir_sin_datos.py` | miden la latencia extremo a extremo y el tiempo de detección «sin datos» |
</details>

## 📁 Estructura

```
del-campo-al-erp/
├── docker-compose.yml     pila completa (demo) + perfil «lorawan» (ChirpStack)
├── plc-sim/               PLC de bombeo simulado (Modbus TCP + panel web)
├── opcua/                 pasarela Modbus → OPC UA (asyncua)
├── simulador/             nodo LoRaWAN simulado + «física» del tanque
├── nodered/               generador de flujos y flows.json (Supervisión + Gestión + tablero)
├── odoo/                  inicialización de la base y cliente JSON-RPC
├── gemelo3d/              gemelo 3D, centro de validación, tanque, tramas, gateway
├── chirpstack/            configuración US915, codec y relé UDP del gateway
├── firmware/              sketches Arduino de los dos Heltec V3 (+ plantillas de credenciales)
├── herramientas/          utilidades de línea de comandos
└── docs/img/              capturas
```

## 🔐 Seguridad

Es un **laboratorio**: MQTT sin autenticación, OPC UA sin cifrado (`SecurityPolicy None`) y Odoo con
`admin/admin`. Úsalo solo en una red aislada. Para algo más serio, añade usuarios y TLS a Mosquitto, políticas
`Basic256Sha256` en OPC UA y credenciales propias en Odoo y ChirpStack. Las credenciales reales (`credenciales*.h`,
`.env`) están en `.gitignore` y **nunca** deben subirse.

## 🎓 Contexto

Práctica Final de **Informática Industrial** (maestría MCIE),
Universidad de Cuenca, 2026. En el banco físico, el PLC es un Controllino Mega. Aquí lo emula un Heltec V3 o
el simulador, con el mismo mapa de registros y la misma lógica.

## 📄 Licencia

Distribuido bajo la **licencia MIT**: puedes usarlo, copiarlo, modificarlo y redistribuirlo libremente, también con
fines comerciales, siempre que conserves el aviso de copyright. Ver [`LICENSE`](LICENSE). Las bibliotecas de
terceros incluidas mantienen sus licencias; ver [`TERCEROS.md`](TERCEROS.md).

© 2026 Jean Carlo Aucapina Lozada
