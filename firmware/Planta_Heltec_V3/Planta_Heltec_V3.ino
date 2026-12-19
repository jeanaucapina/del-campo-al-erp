// Planta_Heltec_V3 - Estacion de bombeo EB-01 emulada en un Heltec WiFi LoRa 32 V3
// Autores: J. Aucapina (MCIE, Universidad de Cuenca) - Proyecto PF, Informatica Industrial.
//
// Emula al PLC de bombeo (Controllino Mega) con sus sensores:
//  * Servidor Modbus TCP :502 con el mapa de la Tabla PF.2 (holding registers, FC3/FC4/FC6):
//      0 presion P1 (0-1023)  1 bomba en marcha (R0)  2 contador de peticiones  3 contador de respuestas
//      4 orden de la bomba (R0, admite FC6)  5 baliza de alarma (R1)  6 rpm  7 temperatura del motor (x10 C)
//  * Logica local en CADA ciclo, haya o no cliente: marcha/paro, proteccion P>818 (8,0 bar) con
//    enclavamiento; se libera con rearme y P<716 (7,0 bar). La proteccion prevalece sobre la red.
//  * Pagina web http://<ip>/ : mueve P1, pulsa marcha/paro/rearme, "desconecta el cable" (cierra el 502).
//  * OLED, boton PRG (GPIO0): pulsacion corta = siguiente pantalla (manometro, bomba/motor, termometro, red);
//    mantenido 2 s = apagar (sueno profundo); PRG o RST lo despiertan.
//  * Comandos serie (115200): p <0-1023> | marcha | paro | rearme | auto on|off | red on|off | status
// Placa: "Heltec WiFi LoRa 32(V3)". Librerias: Adafruit SSD1306 + GFX. WiFi: credenciales_wifi.h (hasta 3 redes; no se sube al repo).

#include <WiFi.h>
#include <WebServer.h>
#include <Wire.h>
#include <Adafruit_GFX.h>
#include <Adafruit_SSD1306.h>
#include "esp_sleep.h"
#include "credenciales_wifi.h"
#ifndef AP_PASS
#define AP_PASS "cambia-esta-clave"   // clave del punto de acceso de respaldo (8 caracteres o mas)
#endif
#ifndef WIFI_SSID2
#define WIFI_SSID2 ""
#define WIFI_PASS2 ""
#endif
#ifndef WIFI_SSID3
#define WIFI_SSID3 ""
#define WIFI_PASS3 ""
#endif

#define PIN_VEXT 36
#define PIN_SDA 17
#define PIN_SCL 18
#define PIN_RST 21
#define PIN_PRG 0
#define UMBRAL_ALTO 818
#define UMBRAL_BAJO 716
#define NPAG 4

Adafruit_SSD1306 oled(128, 64, &Wire, PIN_RST);
WiFiServer mb(502);
WebServer web(80);

// ---- estado del proceso ----
volatile int p1 = 300;            // cuentas de A0 simuladas
bool marcha = false, alarma = false, redOn = true, autoP = false;
bool i16 = false, i17 = false, i18 = false;
float rpm = 0, tMotor = 25.0;
uint16_t hr[16];
uint32_t nReq = 0, nResp = 0;
float angulo = 0;
int pagina = 0;
bool apMode = false;

// ---- Modbus TCP ----
struct Cli { WiFiClient c; uint8_t rx[64]; int n = 0; } cli[2];

void mbExc(WiFiClient &c, uint8_t *h, uint8_t fc, uint8_t code) {
  uint8_t r[9] = {h[0], h[1], 0, 0, 0, 3, h[6], (uint8_t)(fc | 0x80), code};
  c.write(r, 9); nResp++;
}
void mbAtender(WiFiClient &c, uint8_t *m, int len) {       // m = MBAP(7) + PDU
  uint8_t fc = m[7];
  uint16_t a = (m[8] << 8) | m[9], q = (m[10] << 8) | m[11];
  nReq++;
  if (fc == 3 || fc == 4) {
    if (q < 1 || q > 16 || a + q > 16) { mbExc(c, m, fc, 2); return; }
    uint8_t r[9 + 32];
    r[0] = m[0]; r[1] = m[1]; r[2] = 0; r[3] = 0; r[4] = 0; r[5] = 3 + 2 * q; r[6] = m[6]; r[7] = fc; r[8] = 2 * q;
    for (int i = 0; i < q; i++) { r[9 + 2 * i] = hr[a + i] >> 8; r[10 + 2 * i] = hr[a + i] & 0xFF; }
    c.write(r, 9 + 2 * q); nResp++;
  } else if (fc == 6) {
    if (a != 4) { mbExc(c, m, fc, 2); return; }              // solo el registro 4 (orden) es escribible
    hr[4] = q ? 1 : 0;                                        // q = valor
    c.write(m, 12); nResp++;                                  // eco de la peticion
  } else mbExc(c, m, fc, 1);
}
void mbServicio() {
  if (!redOn) return;
  WiFiClient nc = mb.available();
  if (nc) { int k = !cli[0].c.connected() ? 0 : (!cli[1].c.connected() ? 1 : 0); cli[k].c.stop(); cli[k].c = nc; cli[k].n = 0; }
  for (auto &k : cli) {
    if (!k.c.connected()) continue;
    while (k.c.available() && k.n < 64) k.rx[k.n++] = k.c.read();
    while (k.n >= 12) {
      int len = (k.rx[4] << 8) | k.rx[5];
      int tot = 6 + len;
      if (tot > 64 || tot < 8) { k.n = 0; break; }
      if (k.n < tot) break;
      mbAtender(k.c, k.rx, tot);
      memmove(k.rx, k.rx + tot, k.n - tot); k.n -= tot;
    }
  }
}
void redConectar(bool on) {
  if (on == redOn) return;
  redOn = on;
  if (on) mb.begin(); else { for (auto &k : cli) k.c.stop(); mb.stop(); }
  Serial.printf("[RED] Ethernet %s\n", on ? "conectado" : "DESCONECTADO (502 cerrado)");
}

// ---- logica local (cada ciclo, sin depender de la red) ----
void logica(float dt) {
  static uint32_t tAuto = 0;
  if (autoP) { float t = millis() / 1000.0; p1 = 560 + 330 * sin(t * 2 * PI / 40.0); }   // barrido lento: cruza 818 y 716
  int p = constrain(p1 + (int)random(-2, 3), 0, 1023);
  bool orden = hr[4] != 0;
  if (i16) { orden = true; i16 = false; }
  if (i17) { orden = false; i17 = false; }
  if (p > UMBRAL_ALTO) { alarma = true; orden = false; }           // la proteccion prevalece
  if (alarma && i18 && p < UMBRAL_BAJO) alarma = false;
  i18 = false;
  if (alarma) orden = false;
  marcha = orden;
  hr[0] = p; hr[1] = marcha; hr[4] = orden; hr[5] = alarma;
  // dinamica del motor
  float rObj = marcha ? 1450 : 0;
  rpm += constrain(rObj - rpm, -900 * dt, 600 * dt);
  float tObj = 25 + (marcha ? 30 + 25.0 * p / 1023 : 0);
  tMotor += (tObj - tMotor) * dt / 25.0;
  hr[2] = nReq & 0xFFFF; hr[3] = nResp & 0xFFFF; hr[6] = (uint16_t)rpm; hr[7] = (uint16_t)(tMotor * 10);
}

// ---- pantalla ----
void cab(const char *t) {
  oled.setTextSize(1); oled.setCursor(0, 0); oled.print(t);
  oled.setCursor(104, 0); oled.printf("%d/%d", pagina + 1, NPAG);
  oled.drawFastHLine(0, 9, 128, SSD1306_WHITE);
  if (alarma && (millis() / 300) % 2) { oled.fillRect(84, 0, 17, 8, SSD1306_WHITE); oled.setTextColor(SSD1306_BLACK); oled.setCursor(86, 1); oled.print("!!"); oled.setTextColor(SSD1306_WHITE); }
}
void pagManometro() {
  cab("PRESION P1");
  const int cx = 64, cy = 60, R = 40;
  oled.drawCircle(cx, cy, R, SSD1306_WHITE);
  for (int i = 0; i <= 10; i++) {                                 // 0..10 bar sobre 180 grados
    float a = PI - PI * i / 10.0;
    int r0 = (i % 5 == 0) ? R - 9 : R - 5;
    oled.drawLine(cx + r0 * cos(a), cy - r0 * sin(a), cx + (R - 1) * cos(a), cy - (R - 1) * sin(a), SSD1306_WHITE);
    if (i >= 8) oled.drawLine(cx + (R - 12) * cos(a), cy - (R - 12) * sin(a), cx + (R - 9) * cos(a), cy - (R - 9) * sin(a), SSD1306_WHITE);  // zona roja
  }
  oled.setCursor(cx - R + 2, 52); oled.print("0");
  oled.setCursor(cx + R - 14, 52); oled.print("10");
  float a = PI - PI * constrain(hr[0], 0, 1023) / 1023.0;
  oled.drawLine(cx, cy, cx + 32 * cos(a), cy - 32 * sin(a), SSD1306_WHITE);
  oled.fillCircle(cx, cy, 3, SSD1306_WHITE);
  oled.setCursor(0, 12); oled.printf("%.1f bar", hr[0] * 10.0 / 1023);
  oled.setCursor(0, 22); oled.print(alarma ? "PROTEGIDA" : "normal");
}
void impulsor(int cx, int cy, int r, float ang) {
  oled.drawCircle(cx, cy, r, SSD1306_WHITE);
  for (int k = 0; k < 4; k++) {
    float a = ang + k * PI / 2;
    oled.fillTriangle(cx, cy, cx + (r - 3) * cos(a), cy + (r - 3) * sin(a), cx + (r - 8) * cos(a + 0.9), cy + (r - 8) * sin(a + 0.9), SSD1306_WHITE);
  }
  oled.fillCircle(cx, cy, 3, SSD1306_BLACK); oled.drawCircle(cx, cy, 3, SSD1306_WHITE);
}
void pagBomba() {
  cab("BOMBA B-101");
  oled.drawRoundRect(2, 24, 42, 26, 3, SSD1306_WHITE);              // motor electrico
  for (int x = 8; x < 40; x += 5) oled.drawFastVLine(x, 27, 20, SSD1306_WHITE);   // aletas
  oled.fillRect(44, 35, 24, 4, SSD1306_WHITE);                       // eje
  int off = (int)(angulo * 4) % 6; for (int x = 46 + off; x < 66; x += 6) oled.drawFastVLine(x, 35, 4, SSD1306_BLACK);   // el eje "gira"
  impulsor(88, 38, 22, angulo);
  oled.setCursor(0, 12); oled.printf("%4d rpm", (int)rpm);
  oled.setCursor(80, 12); oled.print(marcha ? "R0 ON" : "R0 off");
  oled.setCursor(0, 55); oled.print(alarma ? "R1 ALARMA (enclavada)" : (marcha ? "en marcha" : "parada"));
}
void pagTermometro() {
  cab("TEMP. MOTOR");
  int bx = 24, by = 52;
  oled.drawRoundRect(bx - 5, 12, 10, 38, 5, SSD1306_WHITE);
  oled.fillCircle(bx, by, 8, SSD1306_WHITE);
  int h = (int)(constrain(tMotor, 0, 100) / 100.0 * 34);
  oled.fillRect(bx - 2, 47 - h, 5, h + 2, SSD1306_WHITE);
  for (int i = 0; i <= 5; i++) oled.drawFastHLine(bx + 7, 14 + i * 7, i % 5 == 0 ? 6 : 3, SSD1306_WHITE);
  oled.setTextSize(3); oled.setCursor(46, 20); oled.printf("%.1f", tMotor);
  oled.setTextSize(1); oled.drawCircle(112, 44, 2, SSD1306_WHITE); oled.setCursor(116, 42); oled.print("C");
  oled.setCursor(46, 52); oled.print(tMotor > 60 ? "ALTA" : "motor B-101");
}
void pagRed() {
  cab("RED / PLC");
  oled.setCursor(0, 12); oled.print(apMode ? "AP EB01-Heltec" : "WiFi:"); oled.print(" "); oled.print(apMode ? WiFi.softAPIP() : WiFi.localIP());
  oled.setCursor(0, 22); oled.printf("Modbus :502 %s", redOn ? "ARRIBA" : "CORTADO");
  oled.setCursor(0, 32); oled.printf("req %lu resp %lu", (unsigned long)nReq, (unsigned long)nResp);
  oled.setCursor(0, 44); oled.printf("P%4d M%d A%d O%d", hr[0], hr[1], hr[5], hr[4]);
  oled.setCursor(0, 54); oled.print(apMode ? "web http://ip/" : WiFi.SSID().substring(0, 21));
}
void dibujar() {
  oled.clearDisplay(); oled.setTextColor(SSD1306_WHITE);
  switch (pagina) { case 0: pagManometro(); break; case 1: pagBomba(); break; case 2: pagTermometro(); break; default: pagRed(); }
  oled.display();
}

// ---- web ----
const char PAG[] PROGMEM = R"HTML(<!doctype html><meta charset=utf-8><meta name=viewport content="width=device-width"><title>EB-01 Heltec</title>
<style>body{font:16px system-ui;background:#10161d;color:#e6edf3;max-width:520px;margin:12px auto;padding:0 10px}.k{background:#1b2530;border-radius:10px;padding:10px 14px;margin:8px 0}
button{font-size:16px;padding:10px 14px;margin:3px;border:0;border-radius:8px;background:#2f6fed;color:#fff}.r{background:#d1453b}.g{background:#2e9e5b}input{width:100%}.v{font-size:24px;font-weight:700}</style>
<h3>EB-01 (Heltec) - Modbus TCP :502</h3>
<div class=k>P1 <span class=v id=p></span> cuentas (<span id=b></span> bar)<input type=range min=0 max=1023 id=s oninput="f('p1?v='+this.value)">
<label><input type=checkbox id=au onchange="f('auto?on='+(this.checked?1:0))" style="width:auto"> barrido automatico</label></div>
<div class=k>Bomba <span class=v id=m></span> &nbsp; Alarma <span class=v id=a></span> &nbsp; <span id=rp></span> rpm &nbsp; <span id=t></span> C<br>
<button class=g onclick="f('boton?b=16')">I16 Marcha</button><button class=r onclick="f('boton?b=17')">I17 Paro</button><button onclick="f('boton?b=18')">I18 Rearme</button></div>
<div class=k>Cable Ethernet: <span class=v id=r></span><br><button class=r onclick="f('red?on=0')">Desconectar</button><button class=g onclick="f('red?on=1')">Reconectar</button></div>
<script>function f(u){fetch('/api/'+u,{method:'POST'})}
async function g(){const e=await(await fetch('/api/estado')).json();p.textContent=e.p1;b.textContent=(e.p1*10/1023).toFixed(1);m.textContent=e.marcha?'ON':'off';a.textContent=e.alarma?'ALARMA':'ok';rp.textContent=e.rpm;t.textContent=e.temp;r.textContent=e.red?'conectado':'CORTADO';au.checked=e.auto}
setInterval(g,600);g()</script>)HTML";
void webIniciar() {
  web.on("/", []() { web.send_P(200, "text/html", PAG); });
  web.on("/api/estado", []() {
    char j[200]; snprintf(j, sizeof j, "{\"p1\":%d,\"marcha\":%d,\"alarma\":%d,\"rpm\":%d,\"temp\":%.1f,\"red\":%d,\"auto\":%d}", hr[0], marcha, alarma, (int)rpm, tMotor, redOn, autoP);
    web.sendHeader("Access-Control-Allow-Origin", "*"); web.send(200, "application/json", j); });
  web.on("/api/p1", HTTP_POST, []() { autoP = false; p1 = constrain(web.arg("v").toInt(), 0, 1023); web.send(200, "text/plain", "ok"); });
  web.on("/api/auto", HTTP_POST, []() { autoP = web.arg("on") == "1"; web.send(200, "text/plain", "ok"); });
  web.on("/api/boton", HTTP_POST, []() { int b = web.arg("b").toInt(); if (b == 16) i16 = true; if (b == 17) i17 = true; if (b == 18) i18 = true; web.send(200, "text/plain", "ok"); });
  web.on("/api/red", HTTP_POST, []() { redConectar(web.arg("on") == "1"); web.send(200, "text/plain", "ok"); });
  web.begin();
}

// ---- serie ----
void comando(String c) {
  c.trim();
  if (c.startsWith("p ")) { autoP = false; p1 = constrain(c.substring(2).toInt(), 0, 1023); }
  else if (c == "marcha") i16 = true; else if (c == "paro") i17 = true; else if (c == "rearme") i18 = true;
  else if (c == "auto on") autoP = true; else if (c == "auto off") autoP = false;
  else if (c == "red on") redConectar(true); else if (c == "red off") redConectar(false);
  else if (c == "status") Serial.printf("P1=%u marcha=%d alarma=%d rpm=%d T=%.1f red=%d req=%lu ip=%s wifi=%s\n", hr[0], marcha, alarma, (int)rpm, tMotor, redOn, (unsigned long)nReq, WiFi.localIP().toString().c_str(), WiFi.SSID().c_str());
  else Serial.println("comandos: p <0-1023> | marcha | paro | rearme | auto on|off | red on|off | status");
}

// ---- boton PRG ----
void apagar() {
  oled.clearDisplay(); oled.setTextSize(2); oled.setCursor(10, 14); oled.print("Apagando"); oled.setTextSize(1); oled.setCursor(10, 40); oled.print("PRG o RST: encender"); oled.display();
  delay(900);
  while (digitalRead(PIN_PRG) == LOW) delay(10);               // soltar antes de dormir, si no despierta al instante
  oled.ssd1306_command(SSD1306_DISPLAYOFF); digitalWrite(PIN_VEXT, HIGH);
  WiFi.mode(WIFI_OFF);
  esp_sleep_enable_ext0_wakeup(GPIO_NUM_0, 0);
  esp_deep_sleep_start();
}
void boton() {
  static uint32_t t0 = 0; static bool abajo = false, largo = false;
  bool d = digitalRead(PIN_PRG) == LOW;
  if (d && !abajo) { abajo = true; largo = false; t0 = millis(); }
  if (d && abajo && !largo && millis() - t0 >= 2000) { largo = true; apagar(); }
  if (!d && abajo) { abajo = false; if (!largo && millis() - t0 > 40) pagina = (pagina + 1) % NPAG; }
}

void setup() {
  Serial.begin(115200);
  pinMode(PIN_PRG, INPUT_PULLUP);
  pinMode(PIN_VEXT, OUTPUT); digitalWrite(PIN_VEXT, LOW); delay(50);
  Wire.begin(PIN_SDA, PIN_SCL);
  oled.begin(SSD1306_SWITCHCAPVCC, 0x3C, true, false);
  oled.clearDisplay(); oled.setTextColor(SSD1306_WHITE); oled.setTextSize(2); oled.setCursor(6, 10); oled.print("EB-01"); oled.setTextSize(1); oled.setCursor(6, 36); oled.print("Conectando WiFi..."); oled.display();
  hr[4] = 0;
  // Hasta 3 redes (credenciales_wifi.h): busca cuales estan al alcance y entra en la primera de la lista.
  WiFi.mode(WIFI_STA); WiFi.setAutoReconnect(true);
  const char* ssid[3] = {WIFI_SSID, WIFI_SSID2, WIFI_SSID3};
  const char* clave[3] = {WIFI_PASS, WIFI_PASS2, WIFI_PASS3};
  int n = WiFi.scanNetworks(), elegida = -1;
  for (int k = 0; k < 3 && elegida < 0; k++) {
    if (!strlen(ssid[k])) continue;
    for (int i = 0; i < n; i++) if (WiFi.SSID(i) == ssid[k]) { elegida = k; break; }
  }
  WiFi.scanDelete();
  if (elegida < 0) elegida = 0;                       // ninguna a la vista: intenta la principal
  Serial.printf("[WIFI] %d redes vistas; conectando a \"%s\"\n", n, ssid[elegida]);
  oled.setCursor(6, 48); oled.print(ssid[elegida]); oled.display();
  if (strlen(clave[elegida])) WiFi.begin(ssid[elegida], clave[elegida]); else WiFi.begin(ssid[elegida]);
  uint32_t t = millis();
  while (WiFi.status() != WL_CONNECTED && millis() - t < 15000) { delay(250); boton(); }
  if (WiFi.status() != WL_CONNECTED) { apMode = true; WiFi.mode(WIFI_AP); WiFi.softAP("EB01-Heltec", AP_PASS); }
  Serial.printf("[WIFI] %s %s %s\n", apMode ? "AP 192.168.4.1" : "IP", apMode ? "" : WiFi.localIP().toString().c_str(), apMode ? "" : WiFi.SSID().c_str());
  mb.begin(); webIniciar();
}
void loop() {
  static uint32_t tPrev = millis(), tDib = 0;
  uint32_t ahora = millis(); float dt = (ahora - tPrev) / 1000.0; tPrev = ahora;
  logica(dt);
  mbServicio(); web.handleClient(); boton();
  angulo += rpm / 60.0 * 2 * PI * dt * 0.12;                      // rotacion visible (1450 rpm = ~2,9 vueltas/s en pantalla)
  if (Serial.available()) comando(Serial.readStringUntil('\n'));
  if (ahora - tDib > 90) { tDib = ahora; dibujar(); }
  delay(5);
}
