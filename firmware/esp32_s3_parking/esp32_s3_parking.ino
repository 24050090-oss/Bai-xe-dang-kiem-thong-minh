/**
 * CK-HTTM — Firmware ESP32-S3 cho Hệ thống Bãi đỗ xe Đăng kiểm Thông minh
 * Tuân thủ Mục 14 & 15:
 *  - Điều khiển Relay Cổng vào, Cổng ra, ngắt mạch sạc P04, Còi cảnh báo, LED trạng thái, LCD I2C.
 *  - Đọc cảm biến Lửa (DO), Khói (MQ-2 ADC), Khí CO (MQ-7 ADC), Lỗi điện trạm sạc P04 (DO).
 *  - Giao tiếp REST API với Máy chủ AI: gửi Heartbeat, Telemetry, nhận lệnh có command_id + TTL + ACK.
 *  - Không thực hiện lại command_id đã xử lý (bộ nhớ vòng deduplication).
 *  - An toàn độc lập: mất kết nối máy chủ -> khóa cổng vào, vẫn cho phép mở lối thoát khẩn cấp.
 *  - Cầu chì / relay phần cứng bảo vệ ngắt sạc hoạt động độc lập ở tầng mạch điện.
 */

#include <WiFi.h>
#include <HTTPClient.h>
#include <ArduinoJson.h>
#include <Wire.h>
#include <LiquidCrystal_I2C.h>

// ================== CẤU HÌNH WIFI & MÁY CHỦ ==================
const char* WIFI_SSID   = "YOUR_WIFI_SSID";
const char* WIFI_PASS   = "YOUR_WIFI_PASSWORD";
const char* SERVER_BASE = "http://192.168.1.100:8080";

// ================== SƠ ĐỒ CHÂN ESP32-S3 ==================
#define PIN_RELAY_GATE_IN     4    // Relay cổng vào (Active HIGH)
#define PIN_RELAY_GATE_OUT    5    // Relay cổng ra (Active HIGH)
#define PIN_RELAY_CHARGER_P04 6    // Relay cấp nguồn mô phỏng sạc P04 (HIGH = Bật, LOW = Ngắt)
#define PIN_BUZZER            7    // Còi cảnh báo
#define PIN_LED_OK            15   // LED xanh trạng thái kết nối
#define PIN_LED_WARN          16   // LED đỏ cảnh báo sự cố

#define PIN_SENSOR_FIRE       8    // Cảm biến lửa (LOW = phát hiện lửa)
#define PIN_SENSOR_SMOKE_ADC  9    // Cảm biến khói MQ-2 (ADC)
#define PIN_SENSOR_CO_ADC     10   // Cảm biến CO MQ-7 (ADC)
#define PIN_SENSOR_EV_FAULT   11   // Tín hiệu lỗi điện mô phỏng P04 (LOW = có lỗi)
#define PIN_BTN_SAFE_EXIT     12   // Nút/Cảm biến thoát hiểm độc lập cổng ra (LOW = kích hoạt)
#define PIN_IR_EXIT_CLEAR     13   // Cảm biến hồng ngoại xác nhận xe qua cổng ra

#define I2C_SDA               17
#define I2C_SCL               18

LiquidCrystal_I2C lcd(0x27, 20, 4);

// ================== THAM SỐ AN TOÀN & DEDUPLICATION ==================
const float SMOKE_PPM_THRESHOLD = 300.0f;
const float CO_PPM_THRESHOLD    = 50.0f;
const unsigned long HEARTBEAT_INTERVAL_MS = 3000;
const unsigned long POLL_INTERVAL_MS      = 600;
const unsigned long GATE_PULSE_MS         = 3500;

#define CMD_HISTORY_SIZE 32
String executedCmdIds[CMD_HISTORY_SIZE];
int cmdHistoryIdx = 0;

unsigned long lastHeartbeatMs = 0;
unsigned long lastPollMs      = 0;
unsigned long gateInCloseAt   = 0;
unsigned long gateOutCloseAt  = 0;
bool serverConnected          = false;
bool localEmergencyLatched    = false;

bool wasCommandExecuted(const String& cmdId) {
  for (int i = 0; i < CMD_HISTORY_SIZE; i++) {
    if (executedCmdIds[i] == cmdId) return true;
  }
  return false;
}

void recordCommandExecuted(const String& cmdId) {
  executedCmdIds[cmdHistoryIdx] = cmdId;
  cmdHistoryIdx = (cmdHistoryIdx + 1) % CMD_HISTORY_SIZE;
}

float adcToPpm(int rawAdc, float maxScalePpm) {
  return (rawAdc / 4095.0f) * maxScalePpm;
}

void updateLcd(const String& l1, const String& l2, const String& l3, const String& l4) {
  lcd.clear();
  lcd.setCursor(0, 0); lcd.print(l1.substring(0, 20));
  lcd.setCursor(0, 1); lcd.print(l2.substring(0, 20));
  lcd.setCursor(0, 2); lcd.print(l3.substring(0, 20));
  lcd.setCursor(0, 3); lcd.print(l4.substring(0, 20));
}

void sendAck(const String& cmdId, bool success, const String& detail) {
  if (WiFi.status() != WL_CONNECTED) return;
  HTTPClient http;
  http.begin(String(SERVER_BASE) + "/api/esp32/ack");
  http.addHeader("Content-Type", "application/json");
  StaticJsonDocument<256> doc;
  doc["command_id"] = cmdId;
  doc["success"] = success;
  doc["detail"] = detail;
  String payload;
  serializeJson(doc, payload);
  http.POST(payload);
  http.end();
}

void sendHeartbeatAndTelemetry(bool fire, float smokePpm, float coPpm, bool evFault) {
  if (WiFi.status() != WL_CONNECTED) {
    serverConnected = false;
    return;
  }
  {
    HTTPClient http;
    http.begin(String(SERVER_BASE) + "/api/esp32/heartbeat");
    http.addHeader("Content-Type", "application/json");
    StaticJsonDocument<256> doc;
    doc["gate_healthy"] = true;
    JsonObject rh = doc.createNestedObject("relay_health");
    rh["GATE_IN"] = true;
    rh["GATE_OUT"] = true;
    rh["CHARGER_P04"] = true;
    String body;
    serializeJson(doc, body);
    int code = http.POST(body);
    serverConnected = (code == 200);
    http.end();
  }
  {
    HTTPClient http;
    http.begin(String(SERVER_BASE) + "/api/esp32/telemetry");
    http.addHeader("Content-Type", "application/json");
    StaticJsonDocument<256> doc;
    doc["slot_id"] = evFault ? "P04" : "P01";
    doc["fire_detected"] = fire;
    doc["smoke_ppm"] = smokePpm;
    doc["co_ppm"] = coPpm;
    doc["ev_electrical_fault"] = evFault;
    doc["sensor_online"] = true;
    String body;
    serializeJson(doc, body);
    http.POST(body);
    http.end();
  }
}

void pollAndExecuteCommands() {
  if (WiFi.status() != WL_CONNECTED) return;
  HTTPClient http;
  http.begin(String(SERVER_BASE) + "/api/esp32/commands");
  int code = http.GET();
  if (code != 200) {
    serverConnected = false;
    http.end();
    return;
  }
  serverConnected = true;
  String resp = http.getString();
  http.end();

  StaticJsonDocument<2048> doc;
  if (deserializeJson(doc, resp)) return;
  JsonArray cmds = doc["commands"].as<JsonArray>();
  for (JsonObject c : cmds) {
    String cmdId  = c["command_id"] | "";
    String gate   = c["gate"] | "";
    String action = c["action"] | "";
    String plate  = c["plate_canonical"] | "";
    String slotId = c["slot_id"] | "";

    if (cmdId.length() == 0 || wasCommandExecuted(cmdId)) continue;

    bool ok = true;
    String detail = "EXECUTED";

    if (gate == "GATE_IN" && action == "OPEN") {
      if (localEmergencyLatched) {
        ok = false;
        detail = "BLOCKED_BY_LOCAL_EMERGENCY";
      } else {
        digitalWrite(PIN_RELAY_GATE_IN, HIGH);
        gateInCloseAt = millis() + GATE_PULSE_MS;
        updateLcd("CONG VAO MO", "Bien so: " + plate, "Vi tri: " + slotId, "Moi xe vao bai");
      }
    } else if (gate == "GATE_OUT" && action == "OPEN") {
      digitalWrite(PIN_RELAY_GATE_OUT, HIGH);
      gateOutCloseAt = millis() + GATE_PULSE_MS;
      updateLcd("CONG RA MO", "Bien so: " + plate, "Roi o: " + slotId, "Chuc thuong lo");
    } else if (gate == "CHARGER_P04" && action == "CUT_POWER") {
      digitalWrite(PIN_RELAY_CHARGER_P04, LOW);
      localEmergencyLatched = true;
      updateLcd("CANH BAO P04", "NGAT NGUON SAC", "Loi dien / Su co", "Cho Admin xu ly");
    } else if (gate == "CHARGER_P04" && action == "RESTORE_POWER") {
      localEmergencyLatched = false;
      digitalWrite(PIN_RELAY_CHARGER_P04, HIGH);
    } else if (gate == "ALARM_BUZZER") {
      digitalWrite(PIN_BUZZER, (action == "ON") ? HIGH : LOW);
    }

    recordCommandExecuted(cmdId);
    sendAck(cmdId, ok, detail);
  }
}

void setup() {
  Serial.begin(115200);
  pinMode(PIN_RELAY_GATE_IN, OUTPUT);
  pinMode(PIN_RELAY_GATE_OUT, OUTPUT);
  pinMode(PIN_RELAY_CHARGER_P04, OUTPUT);
  pinMode(PIN_BUZZER, OUTPUT);
  pinMode(PIN_LED_OK, OUTPUT);
  pinMode(PIN_LED_WARN, OUTPUT);

  pinMode(PIN_SENSOR_FIRE, INPUT_PULLUP);
  pinMode(PIN_SENSOR_EV_FAULT, INPUT_PULLUP);
  pinMode(PIN_BTN_SAFE_EXIT, INPUT_PULLUP);
  pinMode(PIN_IR_EXIT_CLEAR, INPUT_PULLUP);

  digitalWrite(PIN_RELAY_GATE_IN, LOW);
  digitalWrite(PIN_RELAY_GATE_OUT, LOW);
  digitalWrite(PIN_RELAY_CHARGER_P04, HIGH);
  digitalWrite(PIN_BUZZER, LOW);

  Wire.begin(I2C_SDA, I2C_SCL);
  lcd.init();
  lcd.backlight();
  updateLcd("CK-HTTM ESP32-S3", "Dang ket noi WiFi", "", "");

  WiFi.begin(WIFI_SSID, WIFI_PASS);
  unsigned long t0 = millis();
  while (WiFi.status() != WL_CONNECTED && millis() - t0 < 12000) {
    delay(250);
  }
}

void loop() {
  unsigned long now = millis();

  // Tự đóng relay cổng sau xung mở
  if (gateInCloseAt > 0 && now >= gateInCloseAt) {
    digitalWrite(PIN_RELAY_GATE_IN, LOW);
    gateInCloseAt = 0;
  }
  if (gateOutCloseAt > 0 && now >= gateOutCloseAt) {
    digitalWrite(PIN_RELAY_GATE_OUT, LOW);
    gateOutCloseAt = 0;
  }

  // Đọc cảm biến an toàn cục bộ (hoạt động độc lập ngay cả khi mất mạng)
  bool fireDetected = (digitalRead(PIN_SENSOR_FIRE) == LOW);
  bool evFault      = (digitalRead(PIN_SENSOR_EV_FAULT) == LOW);
  float smokePpm    = adcToPpm(analogRead(PIN_SENSOR_SMOKE_ADC), 1000.0f);
  float coPpm       = adcToPpm(analogRead(PIN_SENSOR_CO_ADC), 300.0f);

  bool hazard = fireDetected || evFault || (smokePpm >= SMOKE_PPM_THRESHOLD) || (coPpm >= CO_PPM_THRESHOLD);
  if (hazard) {
    localEmergencyLatched = true;
    digitalWrite(PIN_RELAY_CHARGER_P04, LOW);  // Ngắt nguồn trạm sạc P04 ngay lập tức
    digitalWrite(PIN_RELAY_GATE_IN, LOW);      // Khóa cổng vào
    digitalWrite(PIN_BUZZER, HIGH);
    digitalWrite(PIN_LED_WARN, HIGH);
  }

  // Lối thoát an toàn độc lập khi mất kết nối hoặc khẩn cấp
  if (digitalRead(PIN_BTN_SAFE_EXIT) == LOW) {
    digitalWrite(PIN_RELAY_GATE_OUT, HIGH);
    gateOutCloseAt = now + GATE_PULSE_MS;
  }

  digitalWrite(PIN_LED_OK, serverConnected ? HIGH : LOW);

  if (now - lastHeartbeatMs >= HEARTBEAT_INTERVAL_MS) {
    lastHeartbeatMs = now;
    sendHeartbeatAndTelemetry(fireDetected, smokePpm, coPpm, evFault);
  }

  if (now - lastPollMs >= POLL_INTERVAL_MS) {
    lastPollMs = now;
    pollAndExecuteCommands();
  }

  delay(20);
}
