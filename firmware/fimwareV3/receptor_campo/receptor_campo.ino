/*
  receptor_campo.ino - Receptor LoRa con Wi-Fi y panel web para pruebas de alcance
  Carpeta: fimware/fimwareV3/receptor_campo/receptor_campo.ino
  Hardware: ESP32 + DX-LR22-900T22D (UART1: RX=18, TX=19, 9600 baud)
*/

#include <WiFi.h>
#include <WebServer.h>

// ---------- Configuracion Wi-Fi (Hotspot 2.4 GHz del telefono) ----------
const char *WIFI_SSID = "A";
const char *WIFI_PASS = "12345678gg";

// ---------- Configuracion LoRa ----------
#define LORA_RX 18   // GPIO18 (RX1) <- TXD del modem
#define LORA_TX 19   // GPIO19 (TX1) -> RXD del modem
#define LED_PIN 2    // LED integrado para confirmar recepcion visualmente

const bool     RSSI_ACTIVO    = true;  // Poner true solo si el modem tiene AT+DRSSI=1
const uint32_t ESPERA_RSSI_MS = 100;
const int      NO_DISP        = -999;

// ---------- Historial en RAM ----------
struct Registro {
  uint32_t ms;
  uint16_t seq;
  int16_t  rssi;
  uint32_t recibidas;
  uint32_t corruptas;
  uint32_t perdidas;
  char     etiqueta[24];
};

const size_t MAX_REGISTROS = 400;
Registro historial[MAX_REGISTROS];
size_t totalGuardados = 0;
char etiquetaActual[24] = "0m_inicio";

// ---------- Estado ----------
char   linea[140];
size_t n = 0;
bool   desborde = false;

uint32_t recibidas = 0, corruptas = 0, perdidas = 0;
int32_t  ultimoSeq = -1;
int16_t  ultimoRssi = NO_DISP;
uint32_t ultimoMs = 0;

WebServer server(80);

// ---------- Utilidades ----------
void descartar(const char *motivo) {
  corruptas++;
  Serial.print("ERR,");
  Serial.print(motivo);
  Serial.print(",");
  Serial.println(linea);
}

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

void guardarRegistro(uint16_t seq, int16_t rssi) {
  size_t idx = totalGuardados % MAX_REGISTROS;
  historial[idx].ms        = millis();
  historial[idx].seq       = seq;
  historial[idx].rssi      = rssi;
  historial[idx].recibidas = recibidas;
  historial[idx].corruptas = corruptas;
  historial[idx].perdidas  = perdidas;
  strncpy(historial[idx].etiqueta, etiquetaActual, sizeof(historial[idx].etiqueta) - 1);
  historial[idx].etiqueta[sizeof(historial[idx].etiqueta) - 1] = '\0';
  totalGuardados++;
}

// ---------- Procesar trama LoRa ----------
void procesarLinea() {
  linea[n] = '\0';

  bool tieneRssi = false;
  int rssi = NO_DISP;
  if (RSSI_ACTIVO) {
    uint8_t b;
    if (leerByteRSSI(b)) { tieneRssi = true; rssi = (int)b - 255; }
  }

  if (desborde) { descartar("linea_demasiado_larga"); return; }

  char *estrella = strrchr(linea, '*');
  if (linea[0] != '$' || estrella == NULL) { descartar("formato"); return; }

  if (strlen(estrella) != 3 || !isxdigit((uint8_t)estrella[1]) || !isxdigit((uint8_t)estrella[2])) {
    descartar("formato_cc"); return;
  }
  uint8_t ccRecibido = (uint8_t)strtol(estrella + 1, NULL, 16);

  *estrella = '\0';
  char *contenido = linea + 1;
  uint8_t ccCalculado = 0;
  for (char *p = contenido; *p; p++) ccCalculado ^= (uint8_t)*p;
  *estrella = '*';

  if (ccCalculado != ccRecibido) { descartar("checksum"); return; }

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
  if (cantidad != 9) { descartar("campos"); return; }

  long  seqLeido = atol(campo[1]);
  float pm1  = atof(campo[2]), pm25 = atof(campo[3]), pm10 = atof(campo[4]);
  float temp = atof(campo[5]), pres = atof(campo[6]);
  float hum  = atof(campo[7]), lux  = atof(campo[8]);

  if (seqLeido < 0 || seqLeido > 65535 ||
      !enRango(pm1, 0, 1000) || !enRango(pm25, 0, 1000) || !enRango(pm10, 0, 1000) ||
      !enRango(temp, -40, 85) || !enRango(pres, 300, 1100) ||
      !enRango(hum, 0, 100)   || !enRango(lux, 0, 65535)) {
    descartar("rango"); return;
  }

  if (ultimoSeq >= 0) {
    uint16_t diferencia = (uint16_t)((uint16_t)seqLeido - (uint16_t)ultimoSeq);
    if (diferencia == 0) return;
    if (diferencia <= 1000 && diferencia > 1) {
      perdidas += diferencia - 1;
    }
  }
  ultimoSeq  = seqLeido;
  ultimoRssi = tieneRssi ? (int16_t)rssi : NO_DISP;
  ultimoMs   = millis();
  recibidas++;

  guardarRegistro((uint16_t)seqLeido, ultimoRssi);

  digitalWrite(LED_PIN, HIGH);
  Serial.printf("OK,%s,%s,RSSI=%d,rec=%lu,cor=%lu,perd=%lu\n",
                campo[0], campo[1], ultimoRssi,
                (unsigned long)recibidas, (unsigned long)corruptas, (unsigned long)perdidas);
  delay(40);
  digitalWrite(LED_PIN, LOW);
}

// ---------- Pagina Web ----------
const char PAGINA_HTML[] PROGMEM = R"rawliteral(
<!DOCTYPE html>
<html lang="es">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Receptor Campo LoRa</title>
<style>
  body { font-family: system-ui, sans-serif; background: #0f172a; color: #f8fafc; margin: 0; padding: 14px; }
  h2 { margin: 0 0 10px; font-size: 1.15rem; }
  .grid { display: grid; grid-template-columns: 1fr 1fr; gap: 10px; margin-bottom: 12px; }
  .card { background: #1e293b; border-radius: 10px; padding: 12px; text-align: center; }
  .lbl { font-size: 0.78rem; color: #94a3b8; }
  .val { font-size: 1.55rem; font-weight: 700; margin-top: 4px; }
  .row { display: flex; gap: 8px; margin-bottom: 10px; }
  input { flex: 1; padding: 10px; border-radius: 8px; border: 1px solid #334155; background: #1e293b; color: #fff; font-size: 1rem; }
  button, a.btn { padding: 10px 14px; border-radius: 8px; border: none; font-weight: 600; cursor: pointer; text-decoration: none; color: #fff; font-size: 0.9rem; }
  .b-blue { background: #2563eb; }
  .b-green { background: #16a34a; }
  .b-red { background: #dc2626; }
  table { width: 100%; border-collapse: collapse; font-size: 0.84rem; background: #1e293b; border-radius: 8px; overflow: hidden; }
  th, td { padding: 7px 6px; border-bottom: 1px solid #334155; text-align: center; }
  th { background: #334155; }
</style>
</head>
<body>
  <h2>Receptor LoRa - Prueba de Alcance</h2>
  <div class="grid">
    <div class="card"><div class="lbl">Ultimo SEQ</div><div class="val" id="seq">-</div></div>
    <div class="card"><div class="lbl">RSSI (dBm)</div><div class="val" id="rssi">-</div></div>
    <div class="card"><div class="lbl">Recibidas / Perdidas</div><div class="val" id="rp">0 / 0</div></div>
    <div class="card"><div class="lbl">PDR / Hace</div><div class="val" id="pdr">-</div></div>
  </div>

  <div class="row">
    <input id="tag" placeholder="Punto (ej. 150m_arboles)">
    <button class="b-blue" onclick="fijarTag()">Fijar</button>
  </div>
  <div class="row">
    <a class="btn b-green" href="/csv" style="flex:1;text-align:center;">Descargar CSV</a>
    <button class="b-red" onclick="resetear()">Reiniciar</button>
  </div>
  <div style="font-size:0.82rem;color:#94a3b8;margin-bottom:8px;">
    Punto activo: <b id="tagAct" style="color:#38bdf8;">0m_inicio</b> | Corruptas: <b id="cor">0</b>
  </div>

  <table>
    <thead><tr><th>Punto</th><th>SEQ</th><th>RSSI</th><th>Perd.</th></tr></thead>
    <tbody id="tb"></tbody>
  </table>

<script>
async function actualizar() {
  try {
    const r = await fetch('/api');
    const d = await r.json();
    document.getElementById('seq').textContent = d.seq >= 0 ? d.seq : '-';
    document.getElementById('rssi').textContent = d.rssi != -999 ? d.rssi : 'NA';
    document.getElementById('rp').textContent = d.rec + ' / ' + d.perd;
    document.getElementById('cor').textContent = d.cor;
    document.getElementById('tagAct').textContent = d.tag;
    const tot = d.rec + d.perd;
    const pdr = tot > 0 ? ((d.rec * 100) / tot).toFixed(0) + '%' : '-';
    const hace = d.hace_s >= 0 ? d.hace_s + 's' : '-';
    document.getElementById('pdr').textContent = pdr + ' / ' + hace;
    document.getElementById('tb').innerHTML = d.ultimos.map(x =>
      `<tr><td>${x.tag}</td><td>${x.seq}</td><td>${x.rssi == -999 ? 'NA' : x.rssi}</td><td>${x.perd}</td></tr>`
    ).join('');
  } catch (e) {}
}
async function fijarTag() {
  const v = document.getElementById('tag').value.trim();
  if (!v) return;
  await fetch('/tag?v=' + encodeURIComponent(v));
  actualizar();
}
async function resetear() {
  if (!confirm('¿Reiniciar contadores y tabla?')) return;
  await fetch('/reset');
  actualizar();
}
actualizar();
setInterval(actualizar, 1500);
</script>
</body>
</html>
)rawliteral";

void handleRoot() { server.send_P(200, "text/html", PAGINA_HTML); }

void handleApi() {
  long haceS = (ultimoMs > 0) ? (long)((millis() - ultimoMs) / 1000UL) : -1;
  String json = "{";
  json += "\"seq\":" + String(ultimoSeq) + ",";
  json += "\"rssi\":" + String(ultimoRssi) + ",";
  json += "\"rec\":" + String(recibidas) + ",";
  json += "\"cor\":" + String(corruptas) + ",";
  json += "\"perd\":" + String(perdidas) + ",";
  json += "\"hace_s\":" + String(haceS) + ",";
  json += "\"tag\":\"" + String(etiquetaActual) + "\",";
  json += "\"ultimos\":[";

  size_t cant = min(totalGuardados, (size_t)15);
  for (size_t i = 0; i < cant; i++) {
    size_t idx = (totalGuardados - 1 - i) % MAX_REGISTROS;
    if (i > 0) json += ",";
    json += "{\"tag\":\"" + String(historial[idx].etiqueta) + "\",";
    json += "\"seq\":" + String(historial[idx].seq) + ",";
    json += "\"rssi\":" + String(historial[idx].rssi) + ",";
    json += "\"perd\":" + String(historial[idx].perdidas) + "}";
  }
  json += "]}";
  server.send(200, "application/json", json);
}

void handleTag() {
  if (server.hasArg("v")) {
    String v = server.arg("v");
    v.replace(",", "_");
    v.replace("\"", "");
    v.replace("\n", "");
    v.trim();
    if (v.length() > 0) {
      strncpy(etiquetaActual, v.c_str(), sizeof(etiquetaActual) - 1);
      etiquetaActual[sizeof(etiquetaActual) - 1] = '\0';
    }
  }
  server.send(200, "text/plain", etiquetaActual);
}

void handleReset() {
  recibidas = corruptas = perdidas = 0;
  ultimoSeq = -1;
  ultimoRssi = NO_DISP;
  ultimoMs = 0;
  totalGuardados = 0;
  server.send(200, "text/plain", "OK");
}

void handleCsv() {
  String csv = "ms,etiqueta,seq,rssi,recibidas,corruptas,perdidas\n";
  size_t cant = min(totalGuardados, MAX_REGISTROS);
  size_t inicio = (totalGuardados > MAX_REGISTROS) ? (totalGuardados - MAX_REGISTROS) : 0;
  for (size_t i = 0; i < cant; i++) {
    size_t idx = (inicio + i) % MAX_REGISTROS;
    csv += String(historial[idx].ms) + ",";
    csv += String(historial[idx].etiqueta) + ",";
    csv += String(historial[idx].seq) + ",";
    csv += (historial[idx].rssi == NO_DISP ? String("NA") : String(historial[idx].rssi)) + ",";
    csv += String(historial[idx].recibidas) + ",";
    csv += String(historial[idx].corruptas) + ",";
    csv += String(historial[idx].perdidas) + "\n";
  }
  server.sendHeader("Content-Disposition", "attachment; filename=alcance_lora_campo.csv");
  server.send(200, "text/csv", csv);
}

// ---------- Setup y loop ----------
void setup() {
  pinMode(LED_PIN, OUTPUT);
  digitalWrite(LED_PIN, LOW);

  Serial.begin(115200);
  Serial1.begin(9600, SERIAL_8N1, LORA_RX, LORA_TX);

  WiFi.mode(WIFI_STA);
  WiFi.setSleep(false);
  WiFi.begin(WIFI_SSID, WIFI_PASS);

  Serial.print("INFO,conectando_wifi");
  uint32_t t0 = millis();
  while (WiFi.status() != WL_CONNECTED && millis() - t0 < 15000) {
    delay(300);
    Serial.print(".");
  }
  Serial.println();

  if (WiFi.status() == WL_CONNECTED) {
    Serial.print("INFO,wifi_ip=");
    Serial.println(WiFi.localIP());
  } else {
    Serial.println("INFO,wifi_sin_conexion_reintentando_en_fondo");
  }

  server.on("/", handleRoot);
  server.on("/api", handleApi);
  server.on("/tag", handleTag);
  server.on("/reset", handleReset);
  server.on("/csv", handleCsv);
  server.begin();

  Serial.println("INFO,receptor_campo_listo");
}

void loop() {
  server.handleClient();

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