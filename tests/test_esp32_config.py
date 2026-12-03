"""Static firmware contract checks only: these tests never compile or flash C code."""

from pathlib import Path
import re

import pytest

PROJECT = Path(__file__).resolve().parents[1] / "esp32" / "mixer_node"


@pytest.fixture(scope="module")
def firmware():
    """Read the authored module rather than generated build or credential files."""
    return (PROJECT / "main" / "mixer_node.c").read_text(encoding="utf-8")


@pytest.fixture(scope="module")
def kconfig():
    """Inspect the public menu definitions without loading private sdkconfig values."""
    return (PROJECT / "main" / "Kconfig.projbuild").read_text(encoding="utf-8")


def test_isr_only_queues_a_pin_and_yields(firmware):
    """Prevent network, timing, logging, or blocking work from entering the ISR."""
    body = re.search(r"static void button_isr\(void \*arg\)\s*\{(.*?)\n\}", firmware, re.S).group(1)
    calls = set(re.findall(r"\b([A-Za-z_]\w*)\s*\(", body))
    assert calls == {"xQueueSendFromISR", "if", "portYIELD_FROM_ISR"}
    assert "&pin" in body


def test_layout_choice_defaults_to_cycle(kconfig):
    """Both hardware stages must be available through the same menu choice."""
    choice = re.search(r"choice MIXER_BUTTON_LAYOUT\n(.*?)endchoice", kconfig, re.S).group(1)
    assert 'prompt "Button layout"' in choice
    assert "default MIXER_BUTTON_LAYOUT_CYCLE" in choice
    assert 'bool "CYCLE"' in choice
    assert 'bool "DIRECT"' in choice


@pytest.mark.parametrize("symbol,pin", [
    ("CYCLE", 0), ("CASUAL", 4), ("WORKOUT", 5), ("FOCUS", 6), ("KARAOKE", 7),
])
def test_gpio_menu_defaults(kconfig, symbol, pin):
    """Keep the requested BOOT and direct-button pin defaults in Kconfig."""
    block = kconfig.split(f"    config MIXER_BUTTON_{symbol}_GPIO\n", 1)[1]
    first_default = re.search(r"^\s*default (\d+)$", block, re.M).group(1)
    assert int(first_default) == pin
    expected_layout = "CYCLE" if symbol == "CYCLE" else "DIRECT"
    assert f"depends on MIXER_BUTTON_LAYOUT_{expected_layout}" in block.split("\n    config", 1)[0]


def test_one_active_table_per_layout(firmware):
    """The shared button table must select one BOOT entry or four direct entries."""
    table = re.search(r"s_buttons\[\] = \{(.*?)\n\};", firmware, re.S).group(1)
    cycle, direct = re.search(r"#if defined\(CONFIG_MIXER_BUTTON_LAYOUT_CYCLE\)(.*?)#else(.*?)#endif", table, re.S).groups()
    assert re.findall(r'\{CONFIG_MIXER_BUTTON_(\w+)_GPIO, "(\w+)"\}', cycle) == [("CYCLE", "casual")]
    assert re.findall(r'\{CONFIG_MIXER_BUTTON_(\w+)_GPIO, "(\w+)"\}', direct) == [
        ("CASUAL", "casual"), ("WORKOUT", "workout"), ("FOCUS", "focus"), ("KARAOKE", "karaoke"),
    ]


def test_cycle_order_and_first_press(firmware):
    """Check the declared cycle and that the worker advances before selecting its mode."""
    modes = re.search(r"s_cycle_modes\[\] = \{(.*?)\}", firmware).group(1)
    assert re.findall(r'"(\w+)"', modes) == ["casual", "workout", "focus", "karaoke"]
    assert "size_t cycle_index = 0;" in firmware
    assert firmware.index("cycle_index = (cycle_index + 1)") < firmware.index("mode = s_cycle_modes[cycle_index]")


def test_falling_edge_pullups_and_per_button_debounce(firmware):
    """Preserve active-low inputs and a separate 50 ms timestamp for every button."""
    assert ".intr_type = GPIO_INTR_NEGEDGE" in firmware
    assert ".pull_up_en = GPIO_PULLUP_ENABLE" in firmware
    assert "#define BUTTON_DEBOUNCE_US INT64_C(50000)" in firmware
    assert "last_press_us[BUTTON_COUNT]" in firmware
    assert "has_previous_press[BUTTON_COUNT]" in firmware
    assert "now - last_press_us[index] < BUTTON_DEBOUNCE_US" in firmware


def test_mode_publishes_are_retained_qos_one(firmware):
    """Mode selection must use the exact topic, QoS, and retained contract."""
    assert 'publish_message("context/mode", mode, 1, 1);' in firmware
    assert "esp_mqtt_client_enqueue(" in firmware
    assert "s_mqtt_client, topic, payload, 0, qos, retain, true" in firmware


def test_subscribe_inside_connected_handler(firmware):
    """A fresh broker connection must restore the device command subscription."""
    connected = firmware.split("case MQTT_EVENT_CONNECTED:", 1)[1].split("case MQTT_EVENT_DISCONNECTED:", 1)[0]
    assert 'esp_mqtt_client_subscribe(event->client, "device/cmd", 1)' in connected
    assert "event->current_data_offset" in firmware
    assert "event->data_len" in firmware


def test_status_uses_wifi_rssi_every_five_seconds(firmware):
    """Status must be timed in a task and contain the access point's RSSI."""
    assert "#define STATUS_PERIOD_MS 5000" in firmware
    assert "xTaskDelayUntil(&last_wake, pdMS_TO_TICKS(STATUS_PERIOD_MS))" in firmware
    assert "esp_wifi_sta_get_ap_info(&access_point)" in firmware
    assert r'{\"rssi\":%d}' in firmware
    assert 'publish_message("device/status", payload, 0, 0)' in firmware


def test_startup_credentials_and_managed_dependency(kconfig):
    """MQTT must start after WiFi, use menu credentials/URI, and depend on managed MQTT."""
    station = (PROJECT / "main" / "station_example_main.c").read_text()
    assert re.search(r"if \(wifi_init_sta\(\)\)\s*\{\s*mixer_node_start\(\);", station)
    assert "CONFIG_ESP_WIFI_SSID" in station and "CONFIG_ESP_WIFI_PASSWORD" in station
    assert "password:%s" not in station
    assert 'string "MQTT broker URI"' in kconfig
    assert "espressif/mqtt:" in (PROJECT / "main" / "idf_component.yml").read_text()
    cmake = (PROJECT / "main" / "CMakeLists.txt").read_text()
    assert '"mixer_node.c"' in cmake
    for component in ["esp_driver_gpio", "esp_timer", "mqtt"]:
        assert component in cmake
