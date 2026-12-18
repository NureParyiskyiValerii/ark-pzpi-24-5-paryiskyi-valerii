# FocusCube – IoT-клієнт (ESP32)

Прошивка кубика FocusCube для ESP32: визначення стабільної грані за акселерометром MPU6050,
дотик (пауза, продовження, завершення), локальний таймер режимів, світлова й звукова індикація,
журнал подій в енергонезалежній пам'яті, синхронізація годинника та журналу із сервером через HTTPS.
У першому випуску пристрій працює як модель у симуляторі Wokwi.

## Файли

| Файл | Призначення |
|---|---|
| `logic.h`, `logic.cpp` | Бізнес-логіка без залежностей від Arduino: грань, дотик, таймер, журнал, модель годинника |
| `config.h` | Піни, періоди опитування, стандартні режими |
| `hardware.h`, `hardware.cpp` | MPU6050 через I2C, сенсор дотику, RGB-світлодіод, зумер |
| `storage.h`, `storage.cpp` | Налаштування та журнал у NVS (Preferences) |
| `network.h`, `network.cpp` | Wi-Fi, HTTPS-обмін із сервером в окремому завданні FreeRTOS |
| `console.h`, `console.cpp` | Налаштування через послідовний порт |
| `certs.h` | Кореневі сертифікати для перевірки сервера |
| `main.cpp` | `setup()` і головний цикл |
| `sketch.ino` | Точка входу Arduino-проєкту (лише опис модулів) |
| `diagram.json`, `libraries.txt` | Схема та бібліотеки для Wokwi |
| `tests/` | Тести логіки на ПК (`bash tests/run_tests.sh`) |
| `docs/` | UML-діаграми прецедентів і діяльності |

## Запуск у Wokwi

1. Створити проєкт ESP32 на wokwi.com, замінити `sketch.ino`, `diagram.json`, `libraries.txt`
   і додати решту файлів `.h` та `.cpp`. Прошивка збирається ядром Arduino-ESP32 3.3.5
   (перевірено arduino-cli: 1,12 МБ флешу, 57 КБ RAM, без попереджень у власному коді).
2. Запустити сервер (`focuscube-server`) і HTTPS-тунель: `cloudflared tunnel --url http://localhost:8000`.
3. У моніторі порту: `server https://<адреса>.trycloudflare.com`, потім `pair <код>` з
   `POST /api/v1/devices/pairing-codes`.

Команди консолі: `help`, `status`, `settings`, `set <ключ> <значення>`, `faces`, `log`,
`wifi`, `server`, `tls`, `pair`, `unpair`, `sync`, `reboot`, `factory`.
