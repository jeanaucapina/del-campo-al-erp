// Codec de ChirpStack (Device Profiles -> [perfil] -> Payload codec -> JavaScript functions).
// Un solo perfil para los dos nodos; se distingue por puerto y longitud:
//   fPort 2, 10 B : Heltec V3, trama de la guia L10 mas byte de experimento
//       [0] VER(b7-b4)=1 | ALM_T(b3) | ALM_N(b2) | reservados
//       [1..2] TEMP (decimas de C)  [3..4] NIV (decimas de %)
//       [5..8] TS (segundos desde el arranque del nodo)  [9] EXP (numero de experimento)
//   fPort 2,  2 B : temperatura entera en grados C (guia 11.7.6)
//   fPort 10, 4 B : ESP32 PLC 14, contador de mensajes (2 B) + tension del modulo en mV (2 B)
//   fPort 10, 9 B : ESP32 PLC 14 pasarela Modbus TCP, trama de la guia (CAB, TEMP, NIV, TS)

function isoRecepcion(input) {
  return (input.recvTime ? new Date(input.recvTime) : new Date()).toISOString();
}

function decodeUplink(input) {
  var b = input.bytes;
  if (input.fPort === 2 && b.length === 10) {
    if (((b[0] >> 4) & 0x0F) !== 1) { return { errors: ["version no soportada"] }; }
    var ts = ((b[5] << 24) >>> 0) + (b[6] << 16) + (b[7] << 8) + b[8];
    return { data: {
      temperatura: ((b[1] << 8) | b[2]) / 10.0,
      nivel:       ((b[3] << 8) | b[4]) / 10.0,
      alarma_temp: ((b[0] >> 3) & 1) === 1,
      alarma_nivel: ((b[0] >> 2) & 1) === 1,
      ts_s: ts,
      ts_nodo: ts,                       // Heltec sin RTC: segundos desde el arranque del nodo
      ts_iso: isoRecepcion(input),       // hora de recepcion en el servidor (declarar en el informe)
      experimento: b[9]
    } };
  }
  if (input.fPort === 10 && b.length === 9) {          // trama de la guia (Fig. L10.4), via Modbus TCP
    if (((b[0] >> 4) & 0x0F) !== 1) { return { errors: ["version no soportada"] }; }
    var ts9 = ((b[5] << 24) >>> 0) + (b[6] << 16) + (b[7] << 8) + b[8];
    return { data: {
      temperatura: ((b[1] << 8) | b[2]) / 10.0,
      nivel:       ((b[3] << 8) | b[4]) / 10.0,
      alarma_temp: ((b[0] >> 3) & 1) === 1,
      alarma_nivel: ((b[0] >> 2) & 1) === 1,
      ts_s: ts9,
      ts_nodo: ts9,
      ts_iso: isoRecepcion(input)
    } };
  }
  if (input.fPort === 2 && b.length === 2) {
    return { data: { temperature: (b[0] << 8) | b[1] } };
  }
  if (input.fPort === 10 && b.length === 4) {
    return { data: { contador: (b[0] << 8) | b[1], vdd_mV: (b[2] << 8) | b[3] } };
  }
  return { errors: ["fPort/longitud no reconocidos: " + input.fPort + "/" + b.length] };
}

// Sin bajada de aplicacion en esta practica
function encodeDownlink(input) {
  return { fPort: 10, bytes: [0, 0] };
}
