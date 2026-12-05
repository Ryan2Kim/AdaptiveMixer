# Adaptive Mixer ESP32-S3 node

Board: **ESP32-S3 (<BOARD NAME>)**. The exact board model was not supplied; replace the placeholder in your project report with the name printed on your board.

This project started as ESP-IDF's Wi-Fi station example. It now sends button-selected modes over MQTT and reports Wi-Fi signal strength. It uses ESP-IDF **v6.1-beta1** at `C:\esp\v6.1-beta1\esp-idf` and the separately managed **espressif/mqtt 1.1.0** resolved in dependencies.lock.

**No build, flash, target change, or menuconfig command was executed during this implementation.** Existing sdkconfig, managed components, dependencies.lock, and build output were not modified.

## Configure, build, and flash yourself

Use an ESP-IDF PowerShell terminal configured for the installed v6.1-beta1 environment.

```powershell
cd C:\Users\ryank\Documents\adaptive-mixer\esp32\mixer_node
```

The target is already esp32s3 in this project. For a fresh checkout only, select it **before** entering credentials:

```powershell
idf.py set-target esp32s3
```

The manifest already declares espressif/mqtt, and the lockfile resolves version 1.1.0. ESP-IDF 6.x does not bundle ESP-MQTT. Its header remains mqtt_client.h; do not copy older IDF 5.x MQTT component instructions into this project.

Open configuration:

```powershell
idf.py menuconfig
```

Set:

- **Example Configuration -> WiFi SSID / WiFi Password**: your network credentials.
- **Mixer node -> MQTT broker URI**: for example, `mqtt://192.168.1.100:1883`, replacing the example IP with the laptop's actual LAN IPv4 address. localhost/127.0.0.1 on the ESP32 refers to the ESP32, not the laptop.
- **Mixer node -> Button layout**: CYCLE (default) or DIRECT.
- With DIRECT selected, review the four GPIO options. Defaults are casual **4**, workout **16**, focus **46**, and karaoke **13**. Previously saved sdkconfig values override new defaults: explicitly check all four options when switching to DIRECT.

The original station example's authentication and retry options remain available. If Wi-Fi exhausts its configured retries, fix the configuration/network and reset the board. Mixer tasks start only after Wi-Fi obtains an IP.

Save configuration, then run these commands when you are ready:

```powershell
idf.py reconfigure
idf.py build
```

These rebuild commands preserve the existing esp32s3 target and saved Wi-Fi settings. To flash separately afterward:

```powershell
idf.py -p COM5 flash monitor
```

Replace COM5 with the board's actual serial port. Exit the monitor with Ctrl+]. Keep credentials in private sdkconfig, not source code or Git. Build directories, sdkconfig, sdkconfig.old, and managed_components are ignored by the root .gitignore.

The broker must accept connections from the board on port 1883 over the same reachable network. A broker listening only on laptop loopback cannot be reached from the ESP32.

## Stage 1: CYCLE layout

Select **Mixer node -> Button layout -> CYCLE**. Only the on-board BOOT button is configured. Its Kconfig GPIO option is fixed to GPIO0 for this stage. No external buttons are needed.

The initial cycle position is casual, but startup does not publish a mode automatically. Press and release BOOT after startup:

| Press | Published text |
| --- | --- |
| 1 | workout |
| 2 | focus |
| 3 | karaoke |
| 4 | casual |
| 5 | workout |

The interrupt detects the falling edge when the active-low button is pressed. The board already has a BOOT pull-up; the firmware also enables the internal pull-up.

## Stage 2: DIRECT layout and wiring

Select **Mixer node -> Button layout -> DIRECT**, save configuration, rebuild, and flash. No C source rewrite is needed.

Wire each normally-open button between its GPIO and **GND**:

| Button mode | Default GPIO | Wiring |
| --- | --- | --- |
| casual | GPIO4 | GPIO4 -> button -> GND |
| workout | GPIO16 | GPIO16 -> button -> GND |
| focus | GPIO46 | GPIO46 -> button -> GND |
| karaoke | GPIO13 | GPIO13 -> button -> GND |

Internal pull-ups are enabled, so an open button reads high and a pressed button reads low. Use GPIO labels rather than assuming physical header positions. Check the exact board's pinout and existing peripherals before changing pin options. Invalid or duplicated GPIO assignments are rejected at startup.

In DIRECT, each press selects that button's own mode; the previous selection does not affect the result. BOOT is not part of the default DIRECT table.

## Startup levels and GPIO46

During mixer initialization, after Wi-Fi obtains an IP, the firmware configures the selected inputs, waits 20 ms for the pull-ups to settle, and logs each active pin's mode and current level before attaching the interrupt handlers. A released button should read 1; a held button reads 0. A LOW input produces a warning to check wiring/pull-up **if no button is pressed**. Firmware cannot tell a held button from a wiring fault by reading its level alone. Startup sampling does not publish a mode.

Example DIRECT logs (timestamps omitted):

```text
Button startup: pin=4 mode=casual level=1 (released)
Button startup: pin=16 mode=workout level=1 (released)
Button startup: pin=46 mode=focus level=1 (released)
GPIO46 is a strapping pin; its reset level was sampled before input setup
Button startup: pin=13 mode=karaoke level=1 (released)
```

For a LOW input, expect `Button GPIO46 reads LOW at startup; if no button is pressed, check wiring and pull-up` (with the actual affected pin number).

GPIO46's reset-time role is separate from its later button input role. The startup read reports the level **after application input setup**, not the strapping value sampled at reset, and cannot diagnose a board that never boots into the application. Espressif documents that GPIO46 must be floating or LOW to enter the serial bootloader; normal flash boot with GPIO0 HIGH ignores GPIO46. See [Espressif's ESP32-S3 boot-mode guide](https://docs.espressif.com/projects/esptool/en/release-v4/esp32s3/advanced-topics/boot-mode-selection.html#gpio46). The application enables the requested internal pull-up after boot; do not add a permanent external pull-up on GPIO46 based on these button instructions.

## Button processing and debounce

One compile-time array of {gpio, mode} entries describes the active layout. Both layouts use the same ISR and task.

1. The GPIO interrupt copies only the pin number into a 32-entry FreeRTOS queue.
2. It can request a scheduler yield to wake the worker; it never logs or calls MQTT.
3. The worker finds the pin in the table.
4. Each pin has its own last-accepted timestamp from esp_timer_get_time.
5. Further edges for that pin within 50,000 microseconds (50 ms) are ignored. The first accepted edge does not depend on uptime.
6. Stale edges are ignored if the input is no longer low.
7. The worker applies CYCLE or DIRECT logic, logs pin/resulting mode, and queues the publish.

This is a software lockout debounce, not a hardware filter. Falling-edge interrupts mean holding a stable button low does not repeatedly cycle it. The queue is finite; extreme interrupt bursts can fill it and lose edges.

## MQTT behavior

| Topic | Direction | Payload | QoS / retain |
| --- | --- | --- | --- |
| context/mode | board -> broker | casual, workout, focus, or karaoke as plain text | 1 / 1 |
| device/cmd | broker -> board | plain text status from the bridge | subscribe at QoS 1 |
| device/status | board -> broker | {"rssi":-55} | 0 / 0, every 5 seconds while connected |

MQTT starts after Wi-Fi obtains an IP. Automatic MQTT reconnection is enabled with a five-second reconnect interval. Every MQTT_EVENT_CONNECTED handler invocation subscribes to device/cmd again.

The worker uses esp_mqtt_client_enqueue, not a network call from an interrupt. The managed component's MQTT task performs the actual sending. Modes can wait in the outbox during a disconnect, subject to the component's limits and expiry. A negative result is logged as a failed publish request.

RSSI comes from esp_wifi_sta_get_ap_info and is reported in dBm. The first status attempt is five seconds after the status task starts. Offline status intervals are skipped. device/cmd is logged only; it does not execute commands or alter the local cycle position.

Incoming MQTT topic/data buffers are length-delimited. The handler uses their lengths and tracks message fragments instead of assuming null-terminated strings.

## Files and API verification

| File | Role |
| --- | --- |
| main/station_example_main.c | Preserved Wi-Fi station setup, Kconfig credentials, connection retry handling, and startup after an IP is acquired. Credential logging was removed. |
| main/mixer_node.c | Button table, ISR/queue, debounce task, MQTT handlers, RSSI task, and publish logging. |
| main/mixer_node.h | Declares mixer_node_start for station startup. |
| main/Kconfig.projbuild | Existing Wi-Fi options plus broker URI, layout choice, and GPIO options. |
| main/CMakeLists.txt | Registers both C sources and explicit component dependencies, including mqtt and esp_driver_gpio. |
| main/idf_component.yml | Existing managed component declaration; left unchanged. |
| dependencies.lock | Existing espressif/mqtt 1.1.0 / esp32s3 resolution; left unchanged. |
| CMakeLists.txt, sdkconfig.defaults | Original station project bootstrap/defaults; left unchanged. |
| pytest_wifi_station.py, sdkconfig.ci* | Inherited ESP-IDF station size/CI example files; not a mixer hardware test and not executed. |
| README.md | This setup, wiring, and verification guide. |

APIs were checked against these **local** sources:

- Managed `managed_components/espressif__mqtt/include/mqtt_client.h`: esp_mqtt_client_config_t.broker.address.uri; automatic reconnect fields; init/register_event/start; subscribe; enqueue; MQTT event IDs and fragment fields. The component's mqtt_client.c confirms outbox handling.
- Installed IDF `components/esp_driver_gpio/include/driver/gpio.h`: gpio_config, gpio_get_level, gpio_install_isr_service, gpio_isr_handler_add.
- `components/esp_hal_gpio/include/hal/gpio_types.h`: input, pull-up, falling-edge constants, and GPIO validity.
- `components/freertos/FreeRTOS-Kernel/include/freertos/{queue,task,event_groups}.h`: queue/task/event-group APIs. The Xtensa configuration enables xTaskDelayUntil; its portmacro.h defines portYIELD_FROM_ISR.
- `components/esp_timer/include/esp_timer.h`: esp_timer_get_time.
- `components/esp_wifi/include/{esp_wifi,esp_wifi_default,esp_wifi_types_generic}.h`: station APIs, default interface helper, AP information and RSSI field.
- `components/esp_event/include/esp_event.h`, `components/esp_netif/include/esp_netif.h`, and `components/nvs_flash/include/nvs_flash.h`: event loop, network, and NVS initialization.
- Installed `docs/en/api-reference/protocols/mqtt.rst` and the 6.0 protocols migration guide confirm MQTT moved to a managed component in IDF 6.x.

## Checks performed without building

From the repository root:

```powershell
.\.venv\Scripts\python.exe -B -m pytest tests/test_esp32_config.py -q -s -p no:cacheprovider
```

The 17 checks inspect source/configuration contracts: ISR calls, both layout tables, default pins and menu placement, startup level logs/LOW warnings, mode order, debounce, topics, subscription placement, RSSI interval, and managed dependencies. They do not compile C, evaluate electrical behavior, connect to a broker, build, or flash.

## Manual acceptance demo after you build and flash

On the laptop, monitor messages:

```powershell
mosquitto_sub -h localhost -v -t context/mode -t device/status
```

Confirm the serial monitor shows:

- WiFi connected and an IP address.
- MQTT connected and a device/cmd subscription request.
- Button startup for GPIO0 in CYCLE, or GPIO4/16/46/13 (unless overridden) in DIRECT, showing each mode and level. With all buttons released, each should read 1. A LOW input must warn to check wiring if no button is pressed.
- The GPIO46 strapping notice when that pin is configured, followed by Button ready for each active pin.
- Each accepted Button press with pin and resulting mode.
- Each Publish queued with topic, payload, QoS, retained flag, and message ID.
- Publish acknowledged for QoS 1 delivery acknowledgments.
- device/status payloads approximately five seconds apart while connected.

For CYCLE, press BOOT four times with clear releases: workout, focus, karaoke, casual. A stable hold should not repeat. For DIRECT, press each wired button and confirm its own mode. Debounce timestamps are independent per button.

To test incoming command logging from the laptop:

```powershell
mosquitto_pub -h localhost -q 1 -t device/cmd -m mode:workout
```

Start a new context/mode subscriber after a press to confirm the broker replays the retained mode. Disconnect/reconnect the broker and confirm MQTT reconnect/subscription logs.

The Python bridge now handles karaoke through the fixed GainModel rule (drums/bass/other +3 dB, vocals -24 dB). It rejects karaoke feedback labels because that rule is never learned. No firmware behavior changed during this later Python integration.
