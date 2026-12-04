/*
  emisor_campo.ino - Emisor LoRa continuo para medicion de distancias en terreno
  Carpeta: fimware/fimwareV3/emisor_campo/emisor_campo.ino
  Hardware: ESP32 + DX-LR22-900T22D (UART1: RX=18, TX=19, 9600 baud)

  Trama compatible con receptor:
    $N01,SEQ,-999,-999,-999,-999,-999,-999,-999*CC\n
*/

// ---------- Configuracion ----------
#define ID_NODO "N01"
#define LORA_RX 18   // GPIO18 (RX1) <- TXD del modem
#define LORA_TX 19   // GPIO19 (TX1) -> RXD del modem
#define LED_PIN 2    // LED integrado en la mayoria de placas ESP32 Dev Module

const uint32_t INTERVALO_MS = 3000UL;  // 1 paquete cada 3 s

uint16_t seq = 0;

void enviarTramaPrueba() {
  char contenido[96];
  // 9 campos validos: ID,SEQ,PM1,PM25,PM10,TEMP,PRES,HUM,LUX (-999 = no disponible)
  snprintf(contenido, sizeof(contenido),
           "%s,%u,-999,-999,-999,-999,-999,-999,-999",
           ID_NODO, seq);

  uint8_t cc = 0;
  for (size_t i = 0; contenido[i] != '\0'; i++) {
    cc ^= (uint8_t)contenido[i];
  }

  char trama[120];
  snprintf(trama, sizeof(trama), "$%s*%02X\n", contenido, cc);

  digitalWrite(LED_PIN, HIGH);
  Serial1.print(trama);
  Serial1.flush();
  Serial.print("TX: ");
  Serial.print(trama);
  delay(80);
  digitalWrite(LED_PIN, LOW);

  seq++;
}

void setup() {
  pinMode(LED_PIN, OUTPUT);
  digitalWrite(LED_PIN, LOW);

  Serial.begin(115200);
  Serial1.begin(9600, SERIAL_8N1, LORA_RX, LORA_TX);

  Serial.println("INFO,emisor_campo_listo");
}

void loop() {
  enviarTramaPrueba();
  delay(INTERVALO_MS);
}