/*
 * Arduino Nano ESP32-S3: Option 1 Dual-USB HIL Optical Receiver + INT8 Readout
 * - Laser is driven by Shrike Lite FPGA_IO17 (D5 is set to INPUT for safety)
 * - Photodiode TIA (BPW34 + LM358) is read on A0 (GPIO1)
 * - Serial Commands (115200 baud, newline-terminated):
 *     "R"                   -> Replies with averaged BPW34 voltage in mV (e.g. "1042")
 *     "I,v0,v1,...,v7"      -> Runs INT8 readout on 8 MZI modes, replies with class (0..9)
 */
#include <Arduino.h>

#if __has_include("readout_weights.h")
  #include "readout_weights.h"
#else
  #define NUM_MODES 8
  #define NUM_CLASSES 10
  static const float READOUT_W_SCALE = 0.01f;
  static const int8_t READOUT_W[NUM_CLASSES][NUM_MODES] = {0};
  static const int32_t READOUT_B[NUM_CLASSES] = {0};
#endif

const int UNUSED_LASER_PIN = D5; // Kept high-Z; laser is driven by FPGA_IO17
const int PD_PIN           = A0; // GPIO1 (ADC1_CH0) <- LM358 Pin 1

int readOpticalMilliVolts(int samples = 16) {
  long sum = 0;
  for (int i = 0; i < samples; i++) {
    sum += analogReadMilliVolts(PD_PIN);
    delayMicroseconds(150);
  }
  return (int)(sum / samples);
}

int runInt8Readout(const int8_t mzi_out[NUM_MODES]) {
  int best_cls = 0;
  int32_t best_score = INT32_MIN;
  for (int c = 0; c < NUM_CLASSES; c++) {
    int32_t acc = READOUT_B[c];
    for (int m = 0; m < NUM_MODES; m++) {
      acc += (int32_t)READOUT_W[c][m] * (int32_t)mzi_out[m];
    }
    if (acc > best_score) {
      best_score = acc;
      best_cls = c;
    }
  }
  return best_cls;
}

void setup() {
  Serial.begin(115200);
  Serial.setTimeout(20);

  pinMode(UNUSED_LASER_PIN, INPUT); // Prevent contention with FPGA_IO17
  analogReadResolution(12);
  analogSetAttenuation(ADC_11db);
}

void loop() {
  if (!Serial.available()) return;

  String cmd = Serial.readStringUntil('\n');
  cmd.trim();
  if (cmd.length() == 0) return;

  if (cmd.charAt(0) == 'R') {
    Serial.println(readOpticalMilliVolts(16));
  } else if (cmd.charAt(0) == 'I') {
    int8_t vec[NUM_MODES] = {0};
    int idx = 0;
    int pos = cmd.indexOf(',');
    while (pos != -1 && idx < NUM_MODES) {
      int nextPos = cmd.indexOf(',', pos + 1);
      String token = (nextPos == -1) ? cmd.substring(pos + 1) : cmd.substring(pos + 1, nextPos);
      vec[idx++] = (int8_t)constrain(token.toInt(), -127, 127);
      pos = nextPos;
    }
    Serial.println(runInt8Readout(vec));
  }
}