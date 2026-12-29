const int LASER_PIN = D5;  // GPIO8 -> 1k -> BC547 Base
const int PD_PIN    = A0;  // GPIO1 -> LM358 Pin 1

void setup() {
  Serial.begin(115200);
  pinMode(LASER_PIN, OUTPUT);
  digitalWrite(LASER_PIN, LOW);

  analogReadResolution(12);       // 0 - 4095
  analogSetAttenuation(ADC_11db); // Full ~0 - 3.1V range
  delay(1000);
  Serial.println("Ambient_mV,LaserON_mV,Delta_mV");
}

int readAvgMilliVolts(int samples = 16) {
  long sum = 0;
  for (int i = 0; i < samples; i++) {
    sum += analogReadMilliVolts(PD_PIN);
    delayMicroseconds(200);
  }
  return sum / samples;
}

void loop() {
  // 1. Measure ambient light (Laser OFF)
  digitalWrite(LASER_PIN, LOW);
  delay(200);
  int ambient_mV = readAvgMilliVolts();

  // 2. Measure with Laser ON
  digitalWrite(LASER_PIN, HIGH);
  delay(200);
  int laserOn_mV = readAvgMilliVolts();

  // 3. Print results (works in Serial Monitor & Serial Plotter)
  int delta_mV = laserOn_mV - ambient_mV;
  Serial.print(ambient_mV);
  Serial.print(",");
  Serial.print(laserOn_mV);
  Serial.print(",");
  Serial.println(delta_mV);

  delay(300);
}