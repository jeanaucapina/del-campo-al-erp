// =====================================================================
//  PRACTICA FINAL - Nodo del TANQUE TR-01 (derivado de Nodo_Heltec_V3 de F3, que queda intacto)
//  Autores: J. Aucapina (MCIE, Universidad de Cuenca) - Proyecto PF, Informatica Industrial. La AppKey va en credenciales.h (no versionado).
//  Cambios respecto al original:
//   * Arranca directamente en modo LoRaWAN (une por OTAA y envia cada TX_PERIODO_S s).
//   * Nivel y temperatura se pueden FIJAR por serie (para el panel web del tanque via puente USB):
//       nivel N   (0-100 %)     temp N   (0-100 C)     sim on|off (caminata aleatoria)   estado
//     Fijar un valor apaga la simulacion. Cada cambio imprime una linea [ESTADO] que lee el puente.
//   * OLED con dibujos: pagina TANQUE (agua con ola y marcas de alarma 20/90 %), TERMOMETRO
//     (marcas 5/30 C) y RADIO (la pantalla de texto original). PRG corto = siguiente pagina;
//     PRG 1 s = salir de LoRaWAN (como antes). El DR manual sigue disponible con "dr N".
// =====================================================================
//  Nodo LoRaWAN clase A - Heltec WiFi LoRa 32 V3 (ESP32-S3 + SX1262)
//  Practica de dos nodos: union OTAA a una pasarela US915 sub-banda 1 (canales 0-7 + 64)
//  Servidor de red: ChirpStack (region us915_0).
//
//  AHORRO DE ENERGIA: el nodo arranca TOTALMENTE APAGADO (pantalla sin alimentacion,
//  radio SX1262 en sleep, ESP32 en light sleep). Todo se maneja con el boton PRG (GPIO0),
//  por tiempo de pulsacion:
//
//    Estado          Accion                          Resultado
//    --------------  ------------------------------  ---------------------------------------
//    APAGADO         mantener 3 s                    enciende la pantalla (radio apagada)
//    PANTALLA        mantener 1 s (y soltar)         enciende la radio: modo LoRaWAN
//    PANTALLA        mantener 3 s (y soltar)         apaga la pantalla (vuelve a APAGADO)
//    LORAWAN         mantener 1 s                    apaga la radio (vuelve a PANTALLA)
//
//  En modo LoRaWAN el nodo se une por OTAA y envia la temperatura cada TX_PERIODO_S s,
//  como el sketch de la guia (11.7.6). Al salir del modo LoRaWAN la sesion se conserva.
//
//  Payload de 10 bytes, puerto appPort = 2 (big-endian), trama de la guia L10 (Fig. L10.4)
//  mas un byte de experimento:
//    [0]    VER(b7-b4)=1 | ALM_T(b3) | ALM_N(b2) | reservados
//    [1..2] TEMP en decimas de C    [3..4] NIV en decimas de %
//    [5..8] TS = segundos desde el arranque del nodo (millis()/1000; no hay RTC)
//    [9]    EXP = numero de experimento (comando serie "exp N"), para distinguir las pruebas
//  Temperatura y nivel SIMULADOS: parten de 25,0 C y 55,0 % y, en 1 de cada 10 muestras,
//  suben o bajan 1 unidad (como la variacion lenta de un proceso real).
//  Cada paquete enviado se guarda en la flash (/log.csv, LittleFS) con su experimento.
//  Comandos por el monitor serie (115200, solo con la pantalla encendida): dump, borrar, exp N
//  Codec: ../decoder_chirpstack.js
//  Las credenciales OTAA estan en credenciales.h (no se suben al repositorio).
//  Librerias: RadioLib >= 7.x, Adafruit SSD1306 + GFX | Placa: "Heltec WiFi LoRa 32(V3)"
// =====================================================================
#include <RadioLib.h>
#include <Preferences.h>
#include <LittleFS.h>
#include <Wire.h>
#include <Adafruit_GFX.h>
#include <Adafruit_SSD1306.h>
#include "esp_sleep.h"
#include "driver/gpio.h"
#include "credenciales.h"

// --- Pines de la Heltec V3 ---
#define PIN_LORA_SCK   9
#define PIN_LORA_MISO  11
#define PIN_LORA_MOSI  10
#define PIN_LORA_NSS   8
#define PIN_LORA_RST   12
#define PIN_LORA_BUSY  13
#define PIN_LORA_DIO1  14
#define PIN_BOTON      0          // boton PRG (activo en bajo)
#define PIN_LED        35
#define PIN_VEXT       36         // LOW = alimenta la OLED
#define PIN_OLED_SDA   17
#define PIN_OLED_SCL   18
#define PIN_OLED_RST   21
#define PIN_VBAT_ADC   1
#define PIN_VBAT_CTRL  37
#define BAT_FACTOR     4.9f
#define TCXO_V         1.8f

// --- Parametros de LoRaWAN (mismos nombres que la guia, 11.7.6) ---
// Sub-banda US915 del nodo: 1 = canales 0-7 + 64 (region us915_0), la que escucha la pasarela.
// PRUEBA DE FALLO DE LA PARTE II: cambiar este valor a 2 (canales 8-15 + 65), recargar el
// programa y observar en ChirpStack. La pasarela sigue en la sub-banda 1 y el servidor en us915_0.
// Volver a 1 para la operacion normal.
#define SUB_BANDA        1
#define REINTENTO_JOIN_S 30
#define TX_PERIODO_S     5        // en modo LoRaWAN: un envio cada 5 s (la guia usa 15 s; asi se ve antes la variacion)
// Retroceso ADR EXPERIMENTAL (comando "adrx on|off"): la libreria solo baja el DR tras 96 envios sin bajada
// (ADR_ACK_LIMIT 64 + ADR_ACK_DELAY 32 de la especificacion). Para ver la variacion en pocos minutos, este
// programa lo adelanta: tras ADRX_LIMITE envios seguidos sin respuesta, y luego cada ADRX_PASO, primero sube
// la potencia al maximo y, si ya esta al maximo, baja el DR un escalon. No es el comportamiento del estandar.
#define ADRX_LIMITE      3
#define ADRX_PASO        3
#define POT_MAX_DBM      30       // US915: potencia maxima (EIRP) de la banda segun RadioLib
uint8_t appPort       = 2;        // fPort = topico de aplicacion
bool    isTxConfirmed = true;     // con ACK: el servidor responde y asi el nodo sabe si su envio llego (comando "conf on|off")
bool    loraWanAdr    = true;     // ADR habilitado
uint8_t appData[10];              // payload: trama de 10 bytes (ver cabecera)
uint8_t appDataSize   = 0;
uint8_t expId         = 0;        // numero de experimento que se anota en cada paquete
int16_t tempDC = 250, nivDC = 550;  // temperatura (decimas de C) y nivel (decimas de %) simulados
uint8_t procFlags = 0;            // simulador del proceso (bajada LoRaWAN, fPort 10): bit0 = valvula de entrada, bit1 = bomba de salida
uint32_t ultBajadaMs = 0;         // momento de la ultima bajada de proceso aplicada
bool    simAuto = true;           // true = caminata aleatoria; false = valores fijados por serie
uint8_t pagina  = 0;              // 0 tanque, 1 termometro, 2 radio
#define NPAG 3
uint32_t ultTxMs = 0;             // momento del ultimo envio (icono de radio)

// --- Tiempos de pulsacion del boton ---
#define T_ENCENDER_MS    3000     // APAGADO  -> PANTALLA
#define T_LORAWAN_MS     1000     // PANTALLA -> LORAWAN   y   LORAWAN -> PANTALLA
#define T_APAGAR_MS      3000     // PANTALLA -> APAGADO

enum Modo { M_APAGADO, M_PANTALLA, M_LORAWAN };
Modo modo = M_APAGADO;

SX1262 radio = new Module(PIN_LORA_NSS, PIN_LORA_DIO1, PIN_LORA_RST, PIN_LORA_BUSY);
const LoRaWANBand_t Region = US915;
LoRaWANNode node(&radio, &Region, SUB_BANDA);
Preferences nvs;
Adafruit_SSD1306 oled(128, 64, &Wire, PIN_OLED_RST);

bool     oledOn = false;
bool     unido = false;
uint16_t contador = 0;            // mensajes enviados
bool     hayResultado = false, ultimoOk = false;
uint32_t ultFCnt = 0;  uint8_t ultDR = 0;  float ultFreq = 0, ultRSSI = 0, ultSNR = 0;
uint32_t ultToA = 0;   int16_t ultEstado = 0;  bool ultDownlink = false;
uint16_t sinAckSeguidos = 0;      // envios seguidos sin respuesta del servidor (ACK / bajada)
int     ultPot = 0;               // potencia de transmision del ultimo envio (dBm, segun el MAC)
bool    adrExperimental = true;   // retroceso ADR adelantado (ver ADRX_LIMITE)
char    accionAdr[16] = "";       // accion tomada en este envio: pot_max / dr-1 (se anota en el registro)

// ---------------------------------------------------------------------
//  Pantalla: se alimenta solo cuando hace falta (Vext) y se corta al terminar
// ---------------------------------------------------------------------
void pantallaEncender() {
  if (oledOn) return;
  pinMode(PIN_VEXT, OUTPUT);
  digitalWrite(PIN_VEXT, LOW);
  delay(40);
  Wire.begin(PIN_OLED_SDA, PIN_OLED_SCL);
  Wire.setClock(400000);
  oled.begin(SSD1306_SWITCHCAPVCC, 0x3C, true, false);
  oled.setTextColor(SSD1306_WHITE);
  oledOn = true;
}
void pantallaApagar() {
  if (!oledOn) return;
  oled.clearDisplay(); oled.display();
  oled.ssd1306_command(SSD1306_DISPLAYOFF);
  digitalWrite(PIN_VEXT, HIGH);              // corta la alimentacion de la OLED
  Wire.end();
  oledOn = false;
}
// Pantalla de texto: titulo (tamano 2) y hasta tres lineas (tamano 1)
void dibujar(const char* titulo, const char* l1 = "", const char* l2 = "", const char* l3 = "") {
  if (!oledOn) return;
  oled.clearDisplay();
  oled.setTextSize(2); oled.setCursor(0, 0);  oled.print(titulo);
  oled.setTextSize(1);
  oled.setCursor(0, 26); oled.print(l1);
  oled.setCursor(0, 40); oled.print(l2);
  oled.setCursor(0, 54); oled.print(l3);
  oled.display();
}
// ---------------------------------------------------------------------
//  Radio y energia
// ---------------------------------------------------------------------
void radioDormir() { radio.sleep(); }         // SX1262 en reposo profundo (~uA)

uint16_t leerBateria_mV() {
  pinMode(PIN_VBAT_CTRL, OUTPUT); digitalWrite(PIN_VBAT_CTRL, LOW);
  delay(5);
  uint32_t mv = analogReadMilliVolts(PIN_VBAT_ADC);
  digitalWrite(PIN_VBAT_CTRL, HIGH);
  return (uint16_t)(mv * BAT_FACTOR);
}

// Los "nonces" (DevNonce) se guardan en NVS: si se repitieran, el servidor rechazaria la union.
void guardarNonces() { nvs.putBytes("nonces", node.getBufferNonces(), RADIOLIB_LORAWAN_NONCES_BUF_SIZE); }
void cargarNonces() {
  uint8_t buf[RADIOLIB_LORAWAN_NONCES_BUF_SIZE];
  if (nvs.getBytes("nonces", buf, sizeof(buf)) == sizeof(buf)) {
    Serial.printf("[NVS] nonces restaurados (estado %d)\n", node.setBufferNonces(buf));
  } else {
    Serial.println("[NVS] sin nonces guardados: primera union");
  }
}

bool pres() { return digitalRead(PIN_BOTON) == LOW; }

void parpadeo(int n) { for (int i = 0; i < n; i++) { digitalWrite(PIN_LED, HIGH); delay(60); digitalWrite(PIN_LED, LOW); delay(90); } }

// ---------------------------------------------------------------------
//  Union OTAA (una vez al arrancar, y si no se logra, se reintenta al enviar)
// ---------------------------------------------------------------------
bool intentarUnion() {
  Serial.println("[JOIN] intentando union ...");
  dibujar("UNIENDO", "Union OTAA a la red", "LoRaWAN US915 FSB1");
  int16_t st = node.activateOTAA();
  guardarNonces();
  if (st == RADIOLIB_LORAWAN_NEW_SESSION) {
    unido = true;
    node.setADR(loraWanAdr);
    char a[32]; snprintf(a, sizeof(a), "DevAddr %08lX", (unsigned long)node.getDevAddr());
    Serial.printf("[JOIN] Union completada. %s\n", a);
    dibujar("UNIDO", a, "Sesion activa");
    return true;
  }
  Serial.printf("[JOIN] rechazado o sin respuesta (codigo %d)\n", st);
  char e[32]; snprintf(e, sizeof(e), "codigo %d", st);
  dibujar("SIN UNION", e, "Revisa la pasarela");
  return false;
}

// ---------------------------------------------------------------------
//  prepareTxFrame: arma la trama de 10 bytes del payload LoRaWAN
//  (misma funcion que en la guia, 11.7.6, con la trama de la guia L10)
// ---------------------------------------------------------------------
static int16_t pasoAleatorio(int16_t v, int16_t minimo, int16_t maximo) {
  if (random(0, 10) == 0) v += random(0, 2) ? 10 : -10;      // 1 de cada 10 muestras: +-1 unidad
  return v < minimo ? minimo : (v > maximo ? maximo : v);
}
static void prepareTxFrame(uint8_t port) {
  if (simAuto) {
    tempDC = pasoAleatorio(tempDC, 0, 1000);
    nivDC  = pasoAleatorio(nivDC, 0, 1000);
  }
  uint8_t almT = (tempDC < 50  || tempDC > 300) ? 1 : 0;     // fuera de [5, 30] C
  uint8_t almN = (nivDC  < 200 || nivDC  > 900) ? 1 : 0;     // fuera de [20, 90] %
  uint32_t ts = millis() / 1000UL;                           // marca de tiempo relativa al arranque
  appData[0] = (0x1 << 4) | (almT << 3) | (almN << 2);
  appData[1] = tempDC >> 8;  appData[2] = tempDC & 0xFF;
  appData[3] = nivDC >> 8;   appData[4] = nivDC & 0xFF;
  appData[5] = ts >> 24;  appData[6] = (ts >> 16) & 0xFF;  appData[7] = (ts >> 8) & 0xFF;  appData[8] = ts & 0xFF;
  appData[9] = expId;
  appDataSize = 10;
  Serial.printf("[TRAMA] exp=%u temp=%.1f C nivel=%.1f %% almT=%u almN=%u ts=%lu s\n",
                expId, tempDC / 10.0, nivDC / 10.0, almT, almN, (unsigned long)ts);
}

// ---------------------------------------------------------------------
//  Registro de los paquetes enviados en la flash (LittleFS, /log.csv)
// ---------------------------------------------------------------------
#define LOG_ARCHIVO "/log3.csv"      // /log.csv y /log2.csv (formatos anteriores) se conservan sin tocar
void logEscribir(const char* linea) {
  File f = LittleFS.open(LOG_ARCHIVO, FILE_APPEND);
  if (!f) { Serial.println("[LOG] no se pudo abrir el archivo"); return; }
  f.println(linea);
  f.close();
}
void logIniciar() {
  if (!LittleFS.begin(true)) { Serial.println("[LOG] LittleFS no disponible"); return; }
  if (!LittleFS.exists(LOG_ARCHIVO)) logEscribir("ms,exp,fcnt,dr,f_MHz,toa_ms,rc,ack,rssi_dBm,snr_dB,sin_ack_seguidos,pot_dBm,accion,temp_dC,niv_dC,ts_s");
  logEscribir("# arranque");
  File f = LittleFS.open(LOG_ARCHIVO, FILE_READ);
  Serial.printf("[LOG] %s: %u bytes guardados en la flash\n", LOG_ARCHIVO, (unsigned)(f ? f.size() : 0));
  if (f) f.close();
}
void logPaquete(int16_t rc, bool ok) {
  char l[160];
  bool ack = ok && ultDownlink;
  snprintf(l, sizeof(l), "%lu,%u,%lu,%u,%.1f,%lu,%d,%d,%.0f,%.1f,%u,%d,%s,%d,%d,%lu", (unsigned long)millis(), expId,
           (unsigned long)(ok ? ultFCnt : 0), ok ? ultDR : 0, ok ? ultFreq : 0.0f, (unsigned long)(ok ? ultToA : 0),
           rc, (int)ack, ack ? ultRSSI : 0.0f, ack ? ultSNR : 0.0f, (unsigned)sinAckSeguidos,
           ok ? ultPot : 0, accionAdr, tempDC, nivDC, (unsigned long)(millis() / 1000UL));
  logEscribir(l);
}
void logVolcar() {
  File f = LittleFS.open(LOG_ARCHIVO, FILE_READ);
  if (!f) { Serial.println("[LOG] vacio"); return; }
  Serial.println("----- /log.csv -----");
  while (f.available()) Serial.write(f.read());
  Serial.println("----- fin -----");
  f.close();
}

// Selector de DR manual / ADR (definidos mas abajo, junto con las pantallas)
void aplicarDR();
extern bool drManual;
extern uint8_t idxDR;
extern const uint8_t LISTA_DR[];
extern bool loraWanAdr;

// Comandos por el monitor serie: dump, borrar, exp N, dr N, adr on|off, lorawan, pantalla
void irLoRaWAN();
void irPantalla();
extern Modo modo;
extern char lineaUltimo[24];
// Linea de estado que lee el puente USB del panel del tanque (puente_tanque.py)
void imprimirEstado() {
  Serial.printf("[ESTADO] nivel=%.1f temp=%.1f sim=%d modo=%d unido=%d devaddr=%08lX tx=%u ult=%s\n",
                nivDC / 10.0, tempDC / 10.0, (int)simAuto, (int)modo, (int)unido,
                unido ? (unsigned long)node.getDevAddr() : 0UL, contador, lineaUltimo);
}
static int16_t leerDecimas(const char* s) {        // "55.5" -> 555, limitado a 0..1000
  float v = atof(s);
  if (v < 0) v = 0; if (v > 100) v = 100;
  return (int16_t)(v * 10 + 0.5f);
}
void ejecutarComando(char* c) {
  if (!strncmp(c, "nivel ", 6))     { nivDC  = leerDecimas(c + 6); simAuto = false; imprimirEstado(); }
  else if (!strncmp(c, "temp ", 5)) { tempDC = leerDecimas(c + 5); simAuto = false; imprimirEstado(); }
  else if (!strcmp(c, "sim on"))    { simAuto = true;  imprimirEstado(); }
  else if (!strcmp(c, "sim off"))   { simAuto = false; imprimirEstado(); }
  else if (!strcmp(c, "estado"))    imprimirEstado();
  else if (!strcmp(c, "lorawan")) { if (modo != M_LORAWAN) irLoRaWAN(); }          // igual que PRG 1 s desde PANTALLA
  else if (!strcmp(c, "pantalla")) { if (modo == M_LORAWAN) { radioDormir(); irPantalla(); } }
  else if (!strcmp(c, "dump")) logVolcar();
  else if (!strcmp(c, "borrar")) { LittleFS.remove(LOG_ARCHIVO); logIniciar(); Serial.println("[LOG] borrado"); }
  else if (!strncmp(c, "exp ", 4)) { expId = (uint8_t)atoi(c + 4); Serial.printf("[EXP] experimento = %u\n", expId); }
  else if (!strncmp(c, "dr ", 3)) {
    int d = atoi(c + 3);
    if (d < 0 || d > 3) { Serial.println("dr: use 0 a 3"); return; }
    drManual = true;
    for (uint8_t i = 0; i < 4; i++) if (LISTA_DR[i] == d) idxDR = i;
    aplicarDR();
    Serial.printf("[DR] manual: DR%d\n", d);
  } else if (!strcmp(c, "adr on")) { drManual = false; aplicarDR(); Serial.println("[DR] ADR activado"); }
  else if (!strcmp(c, "adr off")) { drManual = true; aplicarDR(); Serial.printf("[DR] ADR apagado, DR%u\n", LISTA_DR[idxDR]); }
  else if (!strcmp(c, "adrx on"))  { adrExperimental = true;  Serial.println("[ADRX] retroceso experimental ACTIVADO"); }
  else if (!strcmp(c, "adrx off")) { adrExperimental = false; Serial.println("[ADRX] retroceso experimental apagado (solo el de la libreria, 96 envios)"); }
  else if (!strcmp(c, "conf on"))  { isTxConfirmed = true;  Serial.println("[TX] envios CON confirmacion"); }
  else if (!strcmp(c, "conf off")) { isTxConfirmed = false; Serial.println("[TX] envios SIN confirmacion"); }
  else Serial.println("comandos: nivel N | temp N | sim on|off | estado | lorawan | pantalla | dump | borrar | exp N | dr N (0-3) | adr on|off | adrx on|off | conf on|off");
}
void atenderSerie() {
  static char buf[24]; static uint8_t n = 0;
  while (Serial.available()) {
    char c = Serial.read();
    if (c == '\n' || c == '\r') { if (n) { buf[n] = 0; ejecutarComando(buf); n = 0; } }
    else if (n < sizeof(buf) - 1) buf[n++] = c;
  }
}


// ---------------------------------------------------------------------
//  Pantallas
// ---------------------------------------------------------------------
char lineaUltimo[24] = "";        // resultado del ultimo envio (se muestra en modo LoRaWAN)

// --- Selector manual de DR (Parte IV: barrido de SF con el ADR desactivado) ---
// Pulsacion corta en modo LORAWAN: pasa al siguiente DR de la lista y apaga el ADR local
// (el del servidor tambien debe desactivarse en el perfil del dispositivo, Paso 11 de la guia).
// DR3..DR0 = SF7..SF10, los unicos de ascendente en US915 sin SF11 ni SF12.
const uint8_t LISTA_DR[] = { 3, 2, 1, 0 };
#define N_DR (sizeof(LISTA_DR) / sizeof(LISTA_DR[0]))
uint8_t idxDR = 0;          // indice en LISTA_DR del DR manual actual
bool    drManual = false;   // false = ADR (loraWanAdr); true = DR fijado a mano, ADR local apagado

void aplicarDR() {
  if (!unido) return;
  if (drManual) { node.setADR(false); node.setDatarate(LISTA_DR[idxDR]); }
  else node.setADR(loraWanAdr);
}
void ciclarDR() {
  drManual = true;
  idxDR = (idxDR + 1) % N_DR;
  aplicarDR();
  Serial.printf("[DR] manual: DR%u (ADR local apagado)\n", LISTA_DR[idxDR]);
}

void pantallaInicio() {           // modo PANTALLA: radio apagada
  char b[24]; snprintf(b, sizeof(b), "Bat %u mV", leerBateria_mV());
  dibujar("RADIO OFF", "LoRaWAN apagado", "1s=LoRaWAN 3s=apagar", b);
}

// --- Pie comun de las paginas dibujadas: cuenta atras y estado de radio ---
void pieRadio(int x, int y, int32_t seg) {
  char s[22];
  if (!unido)        snprintf(s, sizeof(s), "uniendo...");
  else if (seg > 0)  snprintf(s, sizeof(s), "TX en %lds", (long)seg);
  else               snprintf(s, sizeof(s), "enviando");
  oled.setTextSize(1); oled.setCursor(x, y); oled.print(s);
  // icono de antena: ondas durante 1,5 s tras cada envio
  int ax = 120, ay = 2;
  oled.drawFastVLine(ax, ay + 2, 8, SSD1306_WHITE);
  oled.drawLine(ax - 3, ay, ax, ay + 3, SSD1306_WHITE); oled.drawLine(ax + 3, ay, ax, ay + 3, SSD1306_WHITE);
  if (millis() - ultTxMs < 1500) { oled.drawCircle(ax, ay + 3, 6, SSD1306_WHITE); }
}
// Pagina 0: TANQUE con agua animada y marcas de alarma (20 % y 90 %)
void paginaTanque(int32_t seg) {
  const int X = 4, Y = 6, W = 40, H = 56;            // contorno del tanque
  oled.drawRoundRect(X, Y, W, H, 4, SSD1306_WHITE);
  oled.drawFastHLine(X + 12, Y - 3, W - 24, SSD1306_WHITE);     // boca de carga
  oled.drawFastVLine(X + 14, Y - 3, 3, SSD1306_WHITE); oled.drawFastVLine(X + W - 15, Y - 3, 3, SSD1306_WHITE);
  int hIn = H - 4;
  int hAgua = (int)((long)hIn * nivDC / 1000);
  float fase = millis() / 220.0f;
  for (int i = 2; i < W - 2; i++) {                  // columna a columna, con ola senoidal
    int ola = (hAgua > 2 && hAgua < hIn) ? (int)roundf(1.5f * sinf(fase + i * 0.45f)) : 0;
    int top = Y + 2 + hIn - hAgua + ola;
    if (top < Y + 2) top = Y + 2;
    int alto = Y + H - 2 - top;
    if (alto > 0) oled.drawFastVLine(X + i, top, alto, SSD1306_WHITE);
  }
  for (int m : {200, 900}) {                         // marcas de alarma por fuera
    int ym = Y + 2 + hIn - (int)((long)hIn * m / 1000);
    oled.drawFastHLine(X + W + 1, ym, 4, SSD1306_WHITE);
  }
  bool alm = nivDC < 200 || nivDC > 900;
  char s[16];
  oled.setTextSize(1); oled.setCursor(52, 0); oled.print("TR-01 nivel");
  oled.setTextSize(2); oled.setCursor(52, 14); snprintf(s, sizeof(s), "%.1f%%", nivDC / 10.0); oled.print(s);
  oled.setTextSize(1); oled.setCursor(52, 34); snprintf(s, sizeof(s), "T%.1fC%s%s%s", tempDC / 10.0, simAuto ? "~" : "", (procFlags & 1) ? " E" : "", (procFlags & 2) ? " S" : "");
  oled.print(s);
  if (alm && (millis() / 400) % 2) { oled.fillRect(50, 44, 78, 10, SSD1306_WHITE); oled.setTextColor(SSD1306_BLACK);
    oled.setCursor(52, 45); oled.print(nivDC > 900 ? "ALARMA ALTO" : "ALARMA BAJO"); oled.setTextColor(SSD1306_WHITE); }
  pieRadio(52, 56, seg);
}
// Pagina 1: TERMOMETRO (escala 0-50 C, marcas de alarma en 5 y 30 C)
void paginaTermometro(int32_t seg) {
  const int cx = 18, top = 4, bot = 46, r = 8;
  oled.drawRoundRect(cx - 4, top, 9, bot - top + 2, 4, SSD1306_WHITE);
  oled.fillCircle(cx, bot + 6, r, SSD1306_WHITE);
  int t = tempDC > 500 ? 500 : tempDC;
  int h = (int)((long)(bot - top - 2) * t / 500);
  oled.fillRect(cx - 2, bot - h, 5, h + 2, SSD1306_WHITE);
  for (int m : {50, 300}) { int y = bot - (int)((long)(bot - top - 2) * m / 500); oled.drawFastHLine(cx + 6, y, 5, SSD1306_WHITE); }
  for (int k = 0; k <= 50; k += 10) { int y = bot - (int)((long)(bot - top - 2) * k * 10 / 500); oled.drawPixel(cx - 7, y, SSD1306_WHITE); }
  bool alm = tempDC < 50 || tempDC > 300;
  char s[16];
  oled.setTextSize(1); oled.setCursor(40, 0); oled.print("Temperatura");
  oled.setTextSize(2); oled.setCursor(40, 14); snprintf(s, sizeof(s), "%.1fC", tempDC / 10.0); oled.print(s);
  oled.setTextSize(1); oled.setCursor(40, 34); oled.print("normal 5-30 C");
  if (alm && (millis() / 400) % 2) { oled.fillRect(38, 44, 90, 10, SSD1306_WHITE); oled.setTextColor(SSD1306_BLACK);
    oled.setCursor(40, 45); oled.print("ALARMA TEMP"); oled.setTextColor(SSD1306_WHITE); }
  pieRadio(40, 56, seg);
}
void pantallaRadio(int32_t segundosParaEnvio);
void pantallaLoRaWAN(int32_t segundosParaEnvio) {   // modo LORAWAN: pagina segun PRG corto
  if (!oledOn) return;
  if (pagina == 2) { pantallaRadio(segundosParaEnvio); return; }
  oled.clearDisplay();
  if (pagina == 0) paginaTanque(segundosParaEnvio); else paginaTermometro(segundosParaEnvio);
  oled.display();
}
void pantallaRadio(int32_t segundosParaEnvio) {   // pagina 2: la pantalla de texto original
  char a[24], b[24], c[24];
  if (unido) snprintf(a, sizeof(a), "DevAddr %08lX", (unsigned long)node.getDevAddr());
  else       snprintf(a, sizeof(a), "Sin union a la red");
  if (!unido)                     snprintf(b, sizeof(b), "Buscando red...");
  else if (segundosParaEnvio > 0) snprintf(b, sizeof(b), "Envio en %ld s", (long)segundosParaEnvio);
  else                            snprintf(b, sizeof(b), "Enviando...");
  if (drManual) snprintf(c, sizeof(c), "DR%u manual", LISTA_DR[idxDR]);
  else          snprintf(c, sizeof(c), "ADR activo");
  char t[24]; snprintf(t, sizeof(t), "LoRaWAN %s%s", drManual ? "MANUAL" : "ADR", isTxConfirmed ? " ACK" : "");
  dibujar(t, a, b, lineaUltimo[0] ? lineaUltimo : c);
}

// Barra de progreso mientras se mantiene pulsado. escala = ms a fondo de barra, marca = ms de la
// marca intermedia (0 = sin marca), l1/l2 = texto superior.
void dibujarBarra(uint32_t d, uint32_t escala, uint32_t marca, const char* l1, const char* l2) {
  if (!oledOn) return;
  oled.clearDisplay();
  oled.setTextSize(1);
  oled.setCursor(0, 0);  oled.print(l1);
  oled.setCursor(0, 12); oled.print(l2);
  oled.drawRect(0, 34, 128, 14, SSD1306_WHITE);
  int w = (int)(124UL * (d < escala ? d : escala) / escala);
  oled.fillRect(2, 36, w, 10, SSD1306_WHITE);
  if (marca && marca < escala) {
    int x = 2 + (int)(124UL * marca / escala);
    oled.drawFastVLine(x, 30, 4, SSD1306_WHITE);
    oled.drawFastVLine(x, 48, 4, SSD1306_WHITE);
  }
  char t[24]; snprintf(t, sizeof(t), "%.1f s", d / 1000.0);
  oled.setCursor(0, 54); oled.print(t);
  oled.display();
}
void dibujarHoldPantalla(uint32_t d) {
  const char* l2 = d >= T_APAGAR_MS ? "suelta: APAGAR" : (d >= T_LORAWAN_MS ? "suelta: LoRaWAN" : "sigue...");
  dibujarBarra(d, T_APAGAR_MS, T_LORAWAN_MS, "1s LoRaWAN / 3s apagar", l2);
}
void dibujarHoldLoRaWAN(uint32_t d) {
  dibujarBarra(d, T_LORAWAN_MS, 0, "Salir de LoRaWAN", d >= T_LORAWAN_MS ? "suelta" : "sigue...");
}

// Mide cuanto tiempo se mantiene pulsado el boton. Si 'corte' > 0 retorna en cuanto se alcanza.
uint32_t medirPulsacion(uint32_t corte, void (*dib)(uint32_t)) {
  uint32_t t0 = millis();
  while (pres()) {
    uint32_t d = millis() - t0;
    if (dib && oledOn) dib(d);
    if (corte && d >= corte) break;
    delay(30);
  }
  return millis() - t0;
}
bool pulsado() { if (!pres()) return false; delay(25); return pres(); }   // antirrebote
void esperarSoltar() { while (pres()) delay(20); delay(30); }

// ---------------------------------------------------------------------
//  Envio de un mensaje LoRaWAN (la radio solo trabaja durante el envio)
// ---------------------------------------------------------------------
void transmitir() {
  prepareTxFrame(appPort);

  // Comprobacion previa: LoRaWAN no fragmenta. Si la trama (mas los comandos MAC
  // pendientes de subida, FOpts) no cabe en el payload maximo del DR actual, el envio
  // se rechaza con RADIOLIB_ERR_PACKET_TOO_LONG (-4) y no se transmite nada.
  uint8_t maxActual = node.getMaxPayloadLen();
  if (appDataSize > maxActual) {
    Serial.printf("[TX] trama de %u B no cabe: maximo %u B al DR y los comandos MAC actuales\n",
                  appDataSize, maxActual);
    snprintf(lineaUltimo, sizeof(lineaUltimo), "No cabe (max %u B)", maxActual);
    logPaquete(RADIOLIB_ERR_PACKET_TOO_LONG, false);
    radioDormir();
    return;
  }

  uint8_t down[32]; size_t nDown = 0;
  LoRaWANEvent_t evUp, evDown;

  pantallaLoRaWAN(0);
  Serial.printf("[TX] #%u ...\n", contador);
  digitalWrite(PIN_LED, HIGH);
  int16_t st = node.sendReceive(appData, appDataSize, appPort, down, &nDown, isTxConfirmed, &evUp, &evDown);
  digitalWrite(PIN_LED, LOW);
  float rssiRx = radio.getRSSI(), snrRx = radio.getSNR();   // de la bajada; hay que leerlos antes de dormir la radio
  radioDormir();                                   // RF apagada en cuanto termina

  if (st < RADIOLIB_ERR_NONE) {
    Serial.printf("[TX] error %d\n", st);
    snprintf(lineaUltimo, sizeof(lineaUltimo), "Ultimo: ERROR %d", st);
    logPaquete(st, false);
  } else {
    contador++;
    ultFCnt = evUp.fCnt; ultDR = evUp.datarate; ultPot = evUp.power; ultFreq = evUp.freq; ultToA = node.getLastToA();
    ultDownlink = (st > 0);
    // Bajada de proceso: 3 bytes = nivel (decimas de %, big-endian) + banderas. No es una orden de control:
    // reproduce el efecto fisico de la bomba y de la valvula de entrada sobre el nivel del tanque emulado.
    if (st > 0 && evDown.fPort == 10 && nDown == 3) {
      uint16_t n = ((uint16_t)down[0] << 8) | down[1];
      nivDC = n > 1000 ? 1000 : n;  procFlags = down[2] & 0x03;  simAuto = false;  ultBajadaMs = millis();
      Serial.printf("[BAJADA] nivel=%.1f %% valvula_entrada=%u bomba=%u\n", nivDC / 10.0, procFlags & 1, (procFlags >> 1) & 1);
    }
    if (ultDownlink) { ultRSSI = rssiRx; ultSNR = snrRx; sinAckSeguidos = 0; }
    else sinAckSeguidos++;
    Serial.printf("[TX] enviado: FCnt=%lu DR=%u f=%.1f MHz ToA=%lu ms | respuesta del servidor: %s",
                  (unsigned long)ultFCnt, ultDR, ultFreq, (unsigned long)ultToA, ultDownlink ? "SI" : "NO");
    if (ultDownlink) Serial.printf(" (RSSI %.0f dBm, SNR %.1f dB)\n", ultRSSI, ultSNR);
    else Serial.printf(" (%u seguidos sin respuesta)\n", (unsigned)sinAckSeguidos);
    accionAdr[0] = 0;
    if (adrExperimental && !drManual && sinAckSeguidos >= ADRX_LIMITE && (sinAckSeguidos - ADRX_LIMITE) % ADRX_PASO == 0) {
      if (ultPot < POT_MAX_DBM && node.setTxPower(POT_MAX_DBM) == RADIOLIB_ERR_NONE) strcpy(accionAdr, "pot_max");
      else if (ultDR > 0 && node.setDatarate(ultDR - 1) == RADIOLIB_ERR_NONE)        strcpy(accionAdr, "dr-1");
      if (accionAdr[0]) Serial.printf("[ADRX] %u envios sin respuesta: %s\n", (unsigned)sinAckSeguidos, accionAdr);
    }
    if (ultDownlink) snprintf(lineaUltimo, sizeof(lineaUltimo), "DR%u %ddBm OK %.0fdBm", ultDR, ultPot, ultRSSI);
    else             snprintf(lineaUltimo, sizeof(lineaUltimo), "DR%u %ddBm SIN RESP x%u", ultDR, ultPot, (unsigned)sinAckSeguidos);
    logPaquete(st, true);
  }
}

// ---------------------------------------------------------------------
//  Cambios de modo
// ---------------------------------------------------------------------
uint32_t proxEnvioMs = 0, proxJoinMs = 0, ultDibujoMs = 0;

void irApagado() {
  pantallaApagar();
  radioDormir();
  modo = M_APAGADO;
  Serial.println("[MODO] APAGADO: pantalla y radio apagadas. Mantener PRG 3 s para encender");
  Serial.flush();
}
void irPantalla() {
  radioDormir();
  pantallaEncender();
  modo = M_PANTALLA;
  pantallaInicio();
  Serial.println("[MODO] PANTALLA: radio apagada. 1 s = LoRaWAN, 3 s = apagar");
}
void irLoRaWAN() {
  modo = M_LORAWAN;
  proxJoinMs = millis();
  proxEnvioMs = millis() + 3000;
  lineaUltimo[0] = 0;
  ultDibujoMs = 0;
  Serial.println("[MODO] LORAWAN: radio encendida (union OTAA y envio cada 15 s). 1 s = salir");
}

// ---------------------------------------------------------------------
void setup() {
  Serial.begin(115200);
  delay(1500);
  pinMode(PIN_LED, OUTPUT);
  pinMode(PIN_BOTON, INPUT_PULLUP);
  randomSeed(esp_random());
  pinMode(PIN_VEXT, OUTPUT); digitalWrite(PIN_VEXT, HIGH);   // OLED sin alimentacion
  Serial.println("\n=== Nodo Heltec V3 - 2 NODOS (trama 10 B, puerto 2) - US915 FSB1 ===");
  Serial.printf("DevEUI: %016llX\n", (unsigned long long)LW_DEV_EUI);

  SPI.begin(PIN_LORA_SCK, PIN_LORA_MISO, PIN_LORA_MOSI, PIN_LORA_NSS);
  int16_t st = radio.begin(915.0, 125.0, 7, 5, RADIOLIB_LORAWAN_LORA_SYNC_WORD, 10, 8, TCXO_V);
  if (st != RADIOLIB_ERR_NONE) { Serial.printf("[ERROR] radio.begin %d\n", st); while (true) { parpadeo(3); delay(1000); } }
  radio.setDio2AsRfSwitch(true);
  radio.setCurrentLimit(140);

  nvs.begin("lorawan", false);
  st = node.beginOTAA(LW_JOIN_EUI, LW_DEV_EUI, LW_APP_KEY, LW_APP_KEY);   // 1.0.x: NwkKey = AppKey
  if (st != RADIOLIB_ERR_NONE) { Serial.printf("[ERROR] beginOTAA %d\n", st); while (true) { parpadeo(3); delay(1000); } }
  cargarNonces();
  logIniciar();

  irPantalla();
  irLoRaWAN();                                      // TANQUE: entra directo en LoRaWAN (PRG 1 s = salir)
}

void loop() {
  switch (modo) {

    case M_APAGADO:
      if (!pres()) {                                // light sleep hasta que se pulse el boton
        gpio_wakeup_enable((gpio_num_t)PIN_BOTON, GPIO_INTR_LOW_LEVEL);
        esp_sleep_enable_gpio_wakeup();
        Serial.flush();
        esp_light_sleep_start();
      }
      if (pulsado()) {
        digitalWrite(PIN_LED, HIGH);                // el LED indica que se esta midiendo la pulsacion
        uint32_t d = medirPulsacion(T_ENCENDER_MS, nullptr);
        digitalWrite(PIN_LED, LOW);
        if (d >= T_ENCENDER_MS) { irPantalla(); esperarSoltar(); }
      }
      break;

    case M_PANTALLA:
      atenderSerie();
      if (pulsado()) {
        uint32_t d = medirPulsacion(0, dibujarHoldPantalla);   // la accion se decide al soltar
        if (d >= T_APAGAR_MS)        irApagado();
        else if (d >= T_LORAWAN_MS)  irLoRaWAN();
        else                         pantallaInicio();
      }
      delay(20);
      break;

    case M_LORAWAN: {
      atenderSerie();
      if (pulsado()) {
        uint32_t d = medirPulsacion(T_LORAWAN_MS, dibujarHoldLoRaWAN);
        if (d >= T_LORAWAN_MS) { radioDormir(); irPantalla(); esperarSoltar(); break; }
        pagina = (pagina + 1) % NPAG;                // pulsacion corta: siguiente pagina (tanque/termometro/radio)
        esperarSoltar();
        ultDibujoMs = 0;
      }
      uint32_t ahora = millis();
      if (!unido) {
        if ((int32_t)(ahora - proxJoinMs) >= 0) {
          if (intentarUnion()) { proxEnvioMs = millis() + 3000; aplicarDR(); }
          else { radioDormir(); proxJoinMs = millis() + REINTENTO_JOIN_S * 1000UL; Serial.printf("[JOIN] reintento en %d s\n", REINTENTO_JOIN_S); }
          ultDibujoMs = 0;
        }
      } else if ((int32_t)(ahora - proxEnvioMs) >= 0) {
        transmitir();
        ultTxMs = millis();
        imprimirEstado();                            // el puente USB actualiza el panel del tanque
        proxEnvioMs = millis() + TX_PERIODO_S * 1000UL;
        ultDibujoMs = 0;
      }
      if (ultDibujoMs == 0 || millis() - ultDibujoMs >= (pagina == 2 ? 1000UL : 120UL)) {   // paginas dibujadas: animacion
        int32_t falta = unido ? (int32_t)(proxEnvioMs - millis()) / 1000 + 1 : 0;
        pantallaLoRaWAN(falta);
        ultDibujoMs = millis();
      }
      delay(20);
      break;
    }
  }
}
