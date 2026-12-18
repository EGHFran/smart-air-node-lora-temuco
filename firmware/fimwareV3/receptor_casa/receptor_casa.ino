/*
  receptor_casa.ino - Receptor fijo en ventana -> envia paquetes por Wi-Fi a FastAPI/MariaDB
  Carpeta: fimware/fimwareV3/receptor_casa/receptor_casa.ino
*/

#include <WiFi.h>
#include <HTTPClient.h>

// ---------- Configuracion Wi-Fi de casa y PC ----------
const char *WIFI_SSID  = "Piso_2";
const char *WIFI_PASS  = "55772200";
const char *SERVER_URL = "http://192.168.1.48:8001/ingesta";  // Cambia por la IP local de tu PC

// ---------- Configuracion LoRa ----------
#define LORA_RX 18   // GPIO18 (RX1) <- TXD del modem
#define LORA_TX 19   // GPIO19 (TX1) -> RXD del modem
#define LED_PIN 2

const bool     RSSI_ACTIVO    = true;
const uint32_t ESPERA_RSSI_MS = 100;
const int      NO_DISP        = -999;

// ---------- Estado ----------
char   linea[140];
size_t n = 0;
bool   desborde = false;

uint32_t recibidas = 0, corruptas = 0, perdidas = 0;
int32_t  ultimoSeq = -1;
uint32_t ultimoReintentoWifi = 0;

bool enRango(float v, float minimo, float maximo) {
  return (v == NO_DISP) || (v >= minimo && v <= maximo);
}

bool leerByteRSSI(uint8_t &b) {
  uint32_t t = millis();
  while (!Serial1.available()) {
    if (millis() - t > ESPERA_RSSI_MS) return false;
    delay(1);
  }
  b = (uint8_t)Serial1.read();
  return true;
}

void enviarAlServidor(const char *nodo, long seq, int rssi) {
  if (WiFi.status() != WL_CONNECTED) {
    Serial.println("WARN,sin_wifi_paquete_no_enviado");
    return;
  }

  HTTPClient http;
  http.setTimeout(2000);
  http.begin(SERVER_URL);
  http.addHeader("Content-Type", "application/json");

  char json[160];
  snprintf(json, sizeof(json),
           "{\"nodo\":\"%s\",\"seq\":%ld,\"rssi\":%d,\"rec\":%lu,\"cor\":%lu,\"perd\":%lu}",
           nodo, seq, rssi,
           (unsigned long)recibidas, (unsigned long)corruptas, (unsigned long)perdidas);

  int code = http.POST(json);
  if (code == 200) {
    Serial.printf("POST OK | SEQ=%ld RSSI=%d\n", seq, rssi);
  } else {
    Serial.printf("POST ERR (%d) | SEQ=%ld\n", code, seq);
  }
  http.end();
}

void procesarLinea() {
  linea[n] = '\0';

  bool tieneRssi = false;
  int rssi = NO_DISP;
  if (RSSI_ACTIVO) {
    uint8_t b;
    if (leerByteRSSI(b) && b > 0) { tieneRssi = true; rssi = (int)b - 255; }
  }

  if (desborde) { corruptas++; return; }

  char *estrella = strrchr(linea, '*');
  if (linea[0] != '$' || estrella == NULL) { corruptas++; return; }

  if (strlen(estrella) != 3 || !isxdigit((uint8_t)estrella[1]) || !isxdigit((uint8_t)estrella[2])) {
    corruptas++; return;
  }
  uint8_t ccRecibido = (uint8_t)strtol(estrella + 1, NULL, 16);

  *estrella = '\0';
  char *contenido = linea + 1;
  uint8_t ccCalculado = 0;
  for (char *p = contenido; *p; p++) ccCalculado ^= (uint8_t)*p;
  *estrella = '*';

  if (ccCalculado != ccRecibido) { corruptas++; return; }

  char copia[140];
  size_t largo = (size_t)(estrella - linea - 1);
  if (largo >= sizeof(copia)) largo = sizeof(copia) - 1;
  memcpy(copia, contenido, largo);
  copia[largo] = '\0';

  char *campo[9];
  int cantidad = 0;
  char *token = strtok(copia, ",");
  while (token != NULL && cantidad < 10) {
    if (cantidad < 9) campo[cantidad] = token;
    cantidad++;
    token = strtok(NULL, ",");
  }
  if (cantidad != 9) { corruptas++; return; }

  long seqLeido = atol(campo[1]);
  if (seqLeido < 0 || seqLeido > 65535) { corruptas++; return; }

  if (ultimoSeq >= 0) {
    uint16_t dif = (uint16_t)((uint16_t)seqLeido - (uint16_t)ultimoSeq);
    if (dif == 0) return;
    if (dif <= 1000 && dif > 1) perdidas += dif - 1;
  }
  ultimoSeq = seqLeido;
  recibidas++;

  digitalWrite(LED_PIN, HIGH);
  enviarAlServidor(campo[0], seqLeido, tieneRssi ? rssi : NO_DISP);
  digitalWrite(LED_PIN, LOW);
}

void setup() {
  pinMode(LED_PIN, OUTPUT);
  digitalWrite(LED_PIN, LOW);

  Serial.begin(115200);
  Serial1.begin(9600, SERIAL_8N1, LORA_RX, LORA_TX);

  WiFi.mode(WIFI_STA);
  WiFi.setSleep(false);
  WiFi.begin(WIFI_SSID, WIFI_PASS);

  Serial.print("Conectando al Wi-Fi de casa");
  while (WiFi.status() != WL_CONNECTED) {
    delay(400);
    Serial.print(".");
  }
  Serial.print("\nConectado. IP receptor: ");
  Serial.println(WiFi.localIP());
}

void loop() {
  if (WiFi.status() != WL_CONNECTED && millis() - ultimoReintentoWifi > 10000) {
    ultimoReintentoWifi = millis();
    WiFi.reconnect();
  }

  while (Serial1.available()) {
    char c = (char)Serial1.read();
    if (c == '\n') {
      procesarLinea();
      n = 0;
      desborde = false;
    } else if (c != '\r') {
      if (n < sizeof(linea) - 1) linea[n++] = c;
      else desborde = true;
    }
  }
}