// FocusCube – IoT focus timer on ESP32 (Wokwi model).
//
// The firmware is split into modules; setup() and loop() are in main.cpp:
//   logic.*    – business logic without Arduino (face, touch, timer, journal, clock)
//   hardware.* – MPU6050, touch sensor, RGB LED, buzzer
//   storage.*  – settings and journal in NVS
//   network.*  – Wi-Fi and HTTPS exchange with the server (separate FreeRTOS task)
//   console.*  – local configuration over the serial port
