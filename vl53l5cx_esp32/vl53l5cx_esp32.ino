/*
 * VL53L5CX-SATEL (ST PCB4109A) on an ESP32-WROOM-32 DevKit V1, 30-pin.
 *
 * Wiring:
 *   SATEL 1 GND      -> GND
 *   SATEL 2 IOVDD    -> 3V3
 *   SATEL 3 AVDD     -> VIN (5 V, this feeds the SATEL's on-board LDO)
 *   SATEL 4 PWREN    -> 3V3   (or a GPIO, see PIN_PWREN below)
 *   SATEL 5 LPn      -> 3V3   (or a GPIO, see PIN_LPN below)
 *   SATEL 6 SCL      -> GPIO22
 *   SATEL 7 SDA      -> GPIO21
 *   SATEL 8 I2C_RST  -> leave open (already pulled down on the board)
 *   SATEL 9 INT      -> leave open, or GPIO34 if you want interrupt mode
 *
 * Do not add external I2C pull-ups. The SATEL already carries 2.2k to IOVDD.
 *
 * Requires: SparkFun VL53L5CX Arduino Library (Library Manager)
 */

#include <Wire.h>
#include <SparkFun_VL53L5CX_Library.h>

// ---------------------------------------------------------------- config ---

static const int PIN_SDA = 21;
static const int PIN_SCL = 22;

// Set these to a GPIO number only if you routed the pin to the ESP32.
// Leave at -1 if you tied PWREN / LPn straight to 3V3.
static const int PIN_PWREN = 2;   // e.g. 25
static const int PIN_LPN   = 4;   // e.g. 26

static const uint32_t I2C_HZ = 400000;   // 1000000 also works and halves init time
static const uint8_t  ADDR_7BIT = 0x29;  // 0x52 in 8-bit form

SparkFun_VL53L5CX imager;
VL53L5CX_ResultsData frame;

int resolution = 0;
int width = 0;

// ------------------------------------------------------------- bring-up ----

static void powerUpSensor() {
  if (PIN_PWREN >= 0) {
    // PWREN is the enable pin of the SATEL's LDO, so this is a true power cycle.
    pinMode(PIN_PWREN, OUTPUT);
    digitalWrite(PIN_PWREN, LOW);
    delay(20);
    digitalWrite(PIN_PWREN, HIGH);
  }
  if (PIN_LPN >= 0) {
    pinMode(PIN_LPN, OUTPUT);
    digitalWrite(PIN_LPN, HIGH);   // high keeps the I2C interface awake
  }
  delay(100);                      // let AVDD settle before touching the bus
}

static bool sensorAcks() {
  Wire.beginTransmission(ADDR_7BIT);
  return Wire.endTransmission() == 0;
}

void setup() {
  Serial.begin(115200);
  delay(500);
  Serial.println("\nVL53L5CX-SATEL bring-up");

  powerUpSensor();

  Wire.begin(PIN_SDA, PIN_SCL);
  Wire.setClock(I2C_HZ);

  if (!sensorAcks()) {
    Serial.println("No ACK at 0x29.");
    Serial.println("Check: GND, IOVDD on 3V3, AVDD on VIN, PWREN pulled high.");
    while (true) delay(1000);
  }
  Serial.println("Sensor ACKed. Uploading firmware, this takes a few seconds...");

  // The ULD driver assumes a 32-byte Wire buffer. The ESP32's is 128.
  // imager.setWireMaxPacketSize(128);

  const uint32_t t0 = millis();
  if (!imager.begin()) {
    Serial.println("begin() failed: firmware upload did not complete.");
    Serial.println("Usually a brown-out on AVDD. Add a 10-47 uF cap at the SATEL.");
    while (true) delay(1000);
  }
  Serial.printf("Init took %lu ms\n", millis() - t0);

  imager.setResolution(8 * 8);
  resolution = imager.getResolution();
  width = (int)sqrt((float)resolution);

  // 8x8 tops out at 15 Hz. Drop to 4x4 if you want up to 60 Hz.
  imager.setRangingFrequency(15);
  imager.startRanging();

  Serial.printf("Ranging at %dx%d\n\n", width, width);
}

// ----------------------------------------------------------------- loop ----

void loop() {
  if (!imager.isDataReady()) {
    delay(5);
    return;
  }
  if (!imager.getRangingData(&frame)) {
    return;
  }

  int32_t nearest = INT32_MAX;

  // The ULD returns zones transposed relative to the datasheet figure, so we
  // walk columns backwards to print the grid the way the sensor sees the world.
  for (int row = 0; row < width; row++) {
    for (int col = width - 1; col >= 0; col--) {
      const int zone = row * width + col;
      const int16_t mm = frame.distance_mm[zone];
      const uint8_t status = frame.target_status[zone];

      // 5 = valid, 9 = valid but only 50% confidence. Everything else is noise.
      if (status == 5 || status == 9) {
        if (mm < nearest) nearest = mm;
        Serial.printf("%6d", mm);
      } else {
        Serial.print("     .");
      }
    }
    Serial.println();
  }

  if (nearest != INT32_MAX) {
    Serial.printf("nearest: %ld mm\n\n", (long)nearest);
  } else {
    Serial.println("nearest: no valid target\n");
  }
}
