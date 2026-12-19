# Componentes de terceros

Este repositorio incluye copias locales de estas bibliotecas (para que el gemelo funcione sin internet).
Cada una conserva su propia licencia; la licencia MIT del proyecto no las sustituye.

| Componente | Ubicación | Licencia |
|---|---|---|
| [three.js](https://threejs.org) y `OrbitControls` | `gemelo3d/lib/three.module.js`, `gemelo3d/lib/OrbitControls.js` | MIT |
| [MQTT.js](https://github.com/mqttjs/MQTT.js) | `gemelo3d/lib/mqtt.min.js` | MIT |
| [Fira Sans](https://github.com/mozilla/Fira) | `gemelo3d/lib/fira/` | SIL Open Font License 1.1 |

Las imágenes de Docker que se descargan al arrancar (Eclipse Mosquitto, Node-RED, Odoo Community,
PostgreSQL, nginx, ChirpStack, Python) y los paquetes que instalan (`asyncua`, `pymodbus`, `paho-mqtt`,
`node-red-contrib-opcua`, `node-red-dashboard`) se distribuyen bajo sus licencias respectivas.
La configuración de `chirpstack/configuration/` parte de
[chirpstack-docker](https://github.com/chirpstack/chirpstack-docker) (MIT), ajustada a US915 sub-banda 1.
