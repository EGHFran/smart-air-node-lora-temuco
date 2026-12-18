/*
  receptor_wifi.ino - Estacion base dual (HTTP local + MQTT/TLS SenML campus)
  Carpeta: firmware/fimwareV3/receptor_wifi/receptor_wifi.ino
  Hardware: ESP32 + DX-LR22-900T22D (UART1: RX=18, TX=19, 9600 baud)
*/

#include <WiFi.h>
#include <HTTPClient.h>
#include <WiFiClientSecure.h>
#include <MQTT.h>

#include "config.h"  // URL_AIRE, URL_ESPECTRO, WIFI_RED, WIFI_CLAVE, SERVIDOR_IP, CLAVE_DISPOSITIVO, LORA_RX, LORA_TX, CA_PEM
#include "trama.h"   // armarSenml(), aMinusculas(), Ambiental

// ---------- Modo de operacion ----------
// false en el campus mientras 192.168.1.48 no este accesible (evita bloqueos de timeout HTTP)
// true cuando tu servidor Docker este activo y alcanzable
const bool HABILITAR_HTTP_LOCAL = true;

// ---------- Configuracion Plataforma Campus (MQTT + TLS) ----------
static const char *NOMBRE_DEL_SERVIDOR = "proxy";
static constexpr int MQTT_KEEPALIVE_S  = 60;
static constexpr int MQTT_TIMEOUT_MS   = 5000;

WiFiClientSecure tls;
MQTTClient mqtt(1024);
uint32_t proximoIntentoMqttMs = 0;
uint32_t esperaMqttMs = 5000;

// ---------- Configuracion LoRa ----------
#define LED_PIN 2

const bool RSSI_ACTIVO        = true;  // true si el modem tiene AT+DRSSI=1
const uint32_t ESPERA_RSSI_MS = 100;
const int NO_DISP             = -999;

// ---------- Cola de respaldo en RAM para HTTP local ----------
struct Pendiente {
  bool esEspectro;
  char json[320];
};

const size_t MAX_COLA = 24;
Pendiente cola[MAX_COLA];
size_t colaHead = 0, colaTail = 0, colaCount = 0;

// ---------- Estado ----------
char linea[160];
size_t n = 0;
bool desborde = false;

uint32_t recibidas = 0, corruptas = 0, perdidas = 0;
int32_t ultimoSeq = -1;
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

// ---------- Funciones MQTT + TLS (Plataforma Campus) ----------
bool conectarBrokerMqtt() {
  if (WiFi.status() != WL_CONNECTED) return false;
  if (mqtt.connected()) return true;
  if (millis() < proximoIntentoMqttMs) return false;

  IPAddress ip;
  if (!ip.fromString(SERVIDOR_IP)) {
    Serial.println("MQTT config: SERVIDOR_IP no es una IP valida");
    return false;
  }

  tls.stop();
  tls.setTimeout(10);
  tls.setHandshakeTimeout(10);

  if (!tls.connect(ip, SERVIDOR_PUERTO, NOMBRE_DEL_SERVIDOR, CA_PEM, nullptr, nullptr)) {
    char detalle[96];
    tls.lastError(detalle, sizeof(detalle));
    Serial.printf("TLS: fallo (%s)\n", detalle);
    proximoIntentoMqttMs = millis() + esperaMqttMs;
    esperaMqttMs = esperaMqttMs < 60000 ? esperaMqttMs * 2 : 60000;
    return false;
  }

  mqtt.begin(ip, SERVIDOR_PUERTO, tls);
  mqtt.setOptions(MQTT_KEEPALIVE_S, true, MQTT_TIMEOUT_MS);

  if (!mqtt.connect(ID_FISICO, ID_FISICO, CLAVE_DISPOSITIVO, true)) {
    const int codigo = static_cast<int>(mqtt.returnCode());
    Serial.printf("MQTT: rechazado (codigo %d; 4 o 5 = usuario o clave)\n", codigo);
    tls.stop();
    proximoIntentoMqttMs = millis() + esperaMqttMs;
    esperaMqttMs = esperaMqttMs < 60000 ? esperaMqttMs * 2 : 60000;
    return false;
  }

  esperaMqttMs = 5000;
  Serial.println("MQTT: conectado con TLS");
  return true;
}

void publicarSenmlCampus(const char *idNodo, long seq, float pm1, float pm25, float pm10,
                         float temp, float pres, float hum, float lux) {
  char idMin[16];
  aMinusculas(idNodo, idMin, sizeof(idMin));
  if (strcmp(idMin, ID_FISICO) != 0) {
    Serial.printf("MQTT: ID %s no es %s, no se publica\n", idMin, ID_FISICO);
    return;
  }

  Ambiental amb{};
  strncpy(amb.id, idNodo, sizeof(amb.id) - 1);
  amb.seq  = seq;
  amb.pm1  = pm1;
  amb.pm25 = pm25;
  amb.pm10 = pm10;
  amb.temp = temp;
  amb.pres = pres;
  amb.hum  = hum;
  amb.lux  = lux;

  char pack[512];
  if (armarSenml(amb, pack, sizeof(pack)) < 0) return;

  char topico[128];
  snprintf(topico, sizeof(topico), "sitio/%s/dispositivo/%s/pm2_5", SITIO, ID_FISICO);

  if (!conectarBrokerMqtt()) {
    Serial.println("MQTT: sin conexion al broker, trama no publicada en campus");
    return;
  }

  mqtt.loop();
  const bool ok = mqtt.publish(topico, pack, false, 1);  // QoS 1
  Serial.printf("MQTT %s seq %ld -> %s\n", ok ? "OK" : "FALLO", seq, topico);
}

// ---------- Funciones HTTP Local (Docker) ----------
bool postJson(const char *url, const char *payload) {
  if (!HABILITAR_HTTP_LOCAL || WiFi.status() != WL_CONNECTED) return false;

  HTTPClient http;
  http.setTimeout(1500);
  http.begin(url);
  http.addHeader("Content-Type", "application/json");
  int code = http.POST((uint8_t *)payload, strlen(payload));
  http.end();

  return (code == 200);
}

void encolar(bool esEspectro, const char *payload) {
  if (colaCount == MAX_COLA) {
    colaHead = (colaHead + 1) % MAX_COLA;
    colaCount--;
  }
  cola[colaTail].esEspectro = esEspectro;
  strncpy(cola[colaTail].json, payload, sizeof(cola[colaTail].json) - 1);
  cola[colaTail].json[sizeof(cola[colaTail].json) - 1] = '\0';
  colaTail = (colaTail + 1) % MAX_COLA;
  colaCount++;
}

void enviarOEncolar(bool esEspectro, const char *payload) {
  if (!HABILITAR_HTTP_LOCAL) return;
  const char *url = esEspectro ? URL_ESPECTRO : URL_AIRE;
  if (postJson(url, payload)) {
    Serial.printf("HTTP OK (%s)\n", esEspectro ? "ESPECTRO" : "AIRE");
  } else {
    encolar(esEspectro, payload);
    Serial.printf("HTTP WARN,encolado_en_ram (pendientes=%u)\n", (unsigned)colaCount);
  }
}

void vaciarCola() {
  if (!HABILITAR_HTTP_LOCAL) return;
  while (colaCount > 0 && WiFi.status() == WL_CONNECTED) {
    const char *url = cola[colaHead].esEspectro ? URL_ESPECTRO : URL_AIRE;
    if (!postJson(url, cola[colaHead].json)) break;
    colaHead = (colaHead + 1) % MAX_COLA;
    colaCount--;
    Serial.printf("HTTP REINTENTO OK (restantes=%u)\n", (unsigned)colaCount);
  }
}

// ---------- Procesamiento de Tramas LoRa ----------
void procesarLinea() {
  linea[n] = '\0';

  bool tieneRssi = false;
  int rssi = NO_DISP;
  if (RSSI_ACTIVO) {
    uint8_t b;
    if (leerByteRSSI(b)) {
      tieneRssi = true;
      rssi = (int)b - 255;
    }
  }

  if (desborde) {
    corruptas++;
    return;
  }

  char *estrella = strrchr(linea, '*');
  if (linea[0] != '$' || estrella == NULL) {
    corruptas++;
    return;
  }

  if (strlen(estrella) != 3 || !isxdigit((uint8_t)estrella[1]) || !isxdigit((uint8_t)estrella[2])) {
    corruptas++;
    return;
  }
  uint8_t ccRecibido = (uint8_t)strtol(estrella + 1, NULL, 16);

  *estrella = '\0';
  char *contenido = linea + 1;
  uint8_t ccCalculado = 0;
  for (char *p = contenido; *p; p++) ccCalculado ^= (uint8_t)*p;
  *estrella = '*';

  if (ccCalculado != ccRecibido) {
    corruptas++;
    return;
  }

  char copia[160];
  size_t largo = (size_t)(estrella - linea - 1);
  if (largo >= sizeof(copia)) largo = sizeof(copia) - 1;
  memcpy(copia, contenido, largo);
  copia[largo] = '\0';

  char *campo[12];
  int cantidad = 0;
  char *token = strtok(copia, ",");
  while (token != NULL && cantidad < 13) {
    if (cantidad < 12) campo[cantidad] = token;
    cantidad++;
    token = strtok(NULL, ",");
  }

  // 1) Trama de espectro AS7341 ($N01E,SEQ,F1..F8,CLEAR,NIR*CC) -> 12 campos
  if (cantidad == 12 && strlen(campo[0]) > 1 && campo[0][strlen(campo[0]) - 1] == 'E') {
    char json[320];
    snprintf(
      json, sizeof(json),
      "{\"nodo\":\"%s\",\"seq\":%ld,\"f1_415nm\":%ld,\"f2_445nm\":%ld,\"f3_480nm\":%ld,"
      "\"f4_515nm\":%ld,\"f5_555nm\":%ld,\"f6_590nm\":%ld,\"f7_630nm\":%ld,\"f8_680nm\":%ld,"
      "\"clear_ch\":%ld,\"nir\":%ld,\"rssi\":%d}",
      campo[0], atol(campo[1]),
      atol(campo[2]), atol(campo[3]), atol(campo[4]), atol(campo[5]),
      atol(campo[6]), atol(campo[7]), atol(campo[8]), atol(campo[9]),
      atol(campo[10]), atol(campo[11]),
      tieneRssi ? rssi : NO_DISP);
    digitalWrite(LED_PIN, HIGH);
    enviarOEncolar(true, json);
    digitalWrite(LED_PIN, LOW);
    return;
  }

  // 2) Trama ambiental ($N01,SEQ,PM1,PM25,PM10,TEMP,PRES,HUM,LUX*CC) -> 9 campos
  if (cantidad != 9) {
    corruptas++;
    return;
  }

  long seqLeido = atol(campo[1]);
  float pm1 = atof(campo[2]), pm25 = atof(campo[3]), pm10 = atof(campo[4]);
  float temp = atof(campo[5]), pres = atof(campo[6]);
  float hum = atof(campo[7]), lux = atof(campo[8]);

  if (seqLeido < 0 || seqLeido > 65535 || !enRango(pm1, 0, 1000) || !enRango(pm25, 0, 1000) ||
      !enRango(pm10, 0, 1000) || !enRango(temp, -40, 85) || !enRango(pres, 300, 1100) ||
      !enRango(hum, 0, 100) || !enRango(lux, 0, 65535)) {
    corruptas++;
    return;
  }

  if (ultimoSeq >= 0) {
    uint16_t dif = (uint16_t)((uint16_t)seqLeido - (uint16_t)ultimoSeq);
    if (dif == 0) return;
    if (dif <= 1000 && dif > 1) perdidas += dif - 1;
  }
  ultimoSeq = seqLeido;
  recibidas++;

  // Salida Serial de respaldo compatible con registrador.py
  Serial.printf("OK,%s,%s,%s,%s,%s,%s,%s,%s,%s,%d,%lu,%lu,%lu\n",
                campo[0], campo[1], campo[2], campo[3], campo[4],
                campo[5], campo[6], campo[7], campo[8],
                tieneRssi ? rssi : NO_DISP,
                (unsigned long)recibidas, (unsigned long)corruptas, (unsigned long)perdidas);

  char json[320];
  snprintf(
    json, sizeof(json),
    "{\"nodo\":\"%s\",\"seq\":%ld,\"pm1_0\":%.2f,\"pm2_5\":%.2f,\"pm10\":%.2f,"
    "\"temperatura\":%.2f,\"presion\":%.2f,\"humedad\":%.2f,\"lux\":%.2f,"
    "\"rssi\":%d,\"rec\":%lu,\"cor\":%lu,\"perd\":%lu}",
    campo[0], seqLeido, pm1, pm25, pm10, temp, pres, hum, lux,
    tieneRssi ? rssi : NO_DISP,
    (unsigned long)recibidas, (unsigned long)corruptas, (unsigned long)perdidas);

  digitalWrite(LED_PIN, HIGH);
  // 1. Publica en la plataforma IoT del campus (MQTT + TLS + SenML)
  publicarSenmlCampus(campo[0], seqLeido, pm1, pm25, pm10, temp, pres, hum, lux);
  // 2. Mantiene envio HTTP hacia tu servidor local (activo solo si HABILITAR_HTTP_LOCAL = true)
  enviarOEncolar(false, json);
  digitalWrite(LED_PIN, LOW);
}

void setup() {
  pinMode(LED_PIN, OUTPUT);
  digitalWrite(LED_PIN, LOW);

  Serial.begin(115200);
  Serial1.begin(LORA_BAUDIOS, SERIAL_8N1, LORA_RX, LORA_TX);

  tls.setCACert(CA_PEM);

  WiFi.mode(WIFI_STA);
  WiFi.setSleep(false);
  WiFi.begin(WIFI_RED, WIFI_CLAVE);

  Serial.print("Conectando al Wi-Fi");
  uint32_t t0 = millis();
  while (WiFi.status() != WL_CONNECTED && millis() - t0 < 20000) {
    delay(400);
    Serial.print(".");
  }
  Serial.println();
  if (WiFi.status() == WL_CONNECTED) {
    Serial.print("Wi-Fi conectado. IP: ");
    Serial.println(WiFi.localIP());
    conectarBrokerMqtt();
  }
}

void loop() {
  if (WiFi.status() != WL_CONNECTED) {
    if (millis() - ultimoReintentoWifi > 10000) {
      ultimoReintentoWifi = millis();
      WiFi.disconnect(true);
      delay(100);
      WiFi.begin(WIFI_RED, WIFI_CLAVE);
    }
  } else {
    conectarBrokerMqtt();
    mqtt.loop();
    if (colaCount > 0) vaciarCola();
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