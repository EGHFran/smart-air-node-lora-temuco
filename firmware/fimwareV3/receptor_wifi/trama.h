// Trama del nodo (ASCII tipo NMEA) -> registro SenML (RFC 8428) para la plataforma.
// C++ puro, sin Arduino: se prueba en el PC (prueba/prueba_trama.cpp) y se usa igual en el ESP32.
//
// Ambiental: $ID,SEQ,PM1,PM25,PM10,TEMP,PRES,HUM,LUX*CC   (9 campos)
// Espectro:  $IDE,SEQ,F1,F2,F3,F4,F5,F6,F7,F8,CLEAR,NIR*CC (12 campos; por ahora no se publica)
// Checksum:  XOR de los caracteres entre '$' y '*' (convención NMEA). Si el tuyo incluye el '$', cambia CHECKSUM_INCLUYE_DOLAR.
#pragma once
#include <ctype.h>
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#ifndef CHECKSUM_INCLUYE_DOLAR
#define CHECKSUM_INCLUYE_DOLAR 0
#endif

enum class TipoTrama { Invalida, Ambiental, Espectro };

struct Ambiental {
  char id[16];  // tal como viene en la trama (por ejemplo "N01")
  long seq;
  double pm1, pm25, pm10, temp, pres, hum, lux;
};

// Por qué falló, para el registro del puerto serie.
static const char *motivoTrama = "";

static inline int hexADigito(char c) {
  if (c >= '0' && c <= '9') return c - '0';
  c = static_cast<char>(toupper(static_cast<unsigned char>(c)));
  if (c >= 'A' && c <= 'F') return c - 'A' + 10;
  return -1;
}

static inline bool aNumero(const char *s, double &v) {
  if (*s == '\0') return false;
  char *fin = nullptr;
  v = strtod(s, &fin);
  return fin != s && *fin == '\0' && isfinite(v);
}

// Lee una línea (sin \r\n) y llena `a` si es ambiental. Devuelve el tipo; Invalida deja el motivo en motivoTrama.
static inline TipoTrama leerTrama(const char *linea, Ambiental &a) {
  if (linea[0] != '$') { motivoTrama = "no empieza con $"; return TipoTrama::Invalida; }
  const char *ast = strchr(linea, '*');
  if (ast == nullptr || ast[1] == '\0' || ast[2] == '\0' || ast[3] != '\0') { motivoTrama = "sin *CC al final"; return TipoTrama::Invalida; }
  const int h = hexADigito(ast[1]), l = hexADigito(ast[2]);
  if (h < 0 || l < 0) { motivoTrama = "checksum no es hexadecimal"; return TipoTrama::Invalida; }
  unsigned char x = 0;
  for (const char *p = linea + (CHECKSUM_INCLUYE_DOLAR ? 0 : 1); p < ast; ++p) x ^= static_cast<unsigned char>(*p);
  if (x != static_cast<unsigned char>(h * 16 + l)) { motivoTrama = "checksum no coincide"; return TipoTrama::Invalida; }

  char cuerpo[160];
  const size_t largo = static_cast<size_t>(ast - linea - 1);
  if (largo >= sizeof(cuerpo)) { motivoTrama = "trama demasiado larga"; return TipoTrama::Invalida; }
  memcpy(cuerpo, linea + 1, largo);
  cuerpo[largo] = '\0';

  const char *campo[16];
  int n = 0;
  char *p = cuerpo;
  campo[n++] = p;
  for (; *p != '\0'; ++p) {
    if (*p == ',') {
      if (n == 16) { motivoTrama = "demasiados campos"; return TipoTrama::Invalida; }
      *p = '\0';
      campo[n++] = p + 1;
    }
  }
  if (n == 12) return TipoTrama::Espectro;
  if (n != 9) { motivoTrama = "cantidad de campos distinta de 9 y 12"; return TipoTrama::Invalida; }
  if (strlen(campo[0]) == 0 || strlen(campo[0]) >= sizeof(a.id)) { motivoTrama = "ID vacío o largo"; return TipoTrama::Invalida; }
  strcpy(a.id, campo[0]);
  double seq;
  if (!aNumero(campo[1], seq)) { motivoTrama = "SEQ no numérico"; return TipoTrama::Invalida; }
  a.seq = static_cast<long>(seq);
  double *destino[7] = {&a.pm1, &a.pm25, &a.pm10, &a.temp, &a.pres, &a.hum, &a.lux};
  for (int i = 0; i < 7; ++i) {
    if (!aNumero(campo[2 + i], *destino[i])) { motivoTrama = "un valor no es numérico"; return TipoTrama::Invalida; }
  }
  return TipoTrama::Ambiental;
}

// Arma el pack SenML con los códigos de magnitud de la plataforma. LUX no va hasta saber si es lux o la cuenta de F5.
// Devuelve el largo escrito, o -1 si no cupo.
static inline int armarSenml(const Ambiental &a, char *salida, size_t tam) {
  const int n = snprintf(salida, tam,
                         "[{\"n\":\"pm1\",\"u\":\"ug/m3\",\"v\":%.6g},"
                         "{\"n\":\"pm2_5\",\"u\":\"ug/m3\",\"v\":%.6g},"
                         "{\"n\":\"pm10\",\"u\":\"ug/m3\",\"v\":%.6g},"
                         "{\"n\":\"temperatura\",\"u\":\"Cel\",\"v\":%.6g},"
                         "{\"n\":\"presion\",\"u\":\"hPa\",\"v\":%.6g},"
                         "{\"n\":\"humedad\",\"u\":\"%%RH\",\"v\":%.6g}]",
                         a.pm1, a.pm25, a.pm10, a.temp, a.pres, a.hum);
  return n > 0 && static_cast<size_t>(n) < tam ? n : -1;
}

// "N01" -> "n01": el identificador físico del alta va en minúsculas.
static inline void aMinusculas(const char *origen, char *destino, size_t tam) {
  size_t i = 0;
  for (; origen[i] != '\0' && i + 1 < tam; ++i) destino[i] = static_cast<char>(tolower(static_cast<unsigned char>(origen[i])));
  destino[i] = '\0';
}
