/* Adaptive Mixer buttons and MQTT, using ESP-IDF 6.1 and managed ESP-MQTT. */
#include <inttypes.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>

#include "sdkconfig.h"
#include "driver/gpio.h"
#include "esp_err.h"
#include "esp_event.h"
#include "esp_log.h"
#include "esp_timer.h"
#include "esp_wifi.h"
#include "freertos/FreeRTOS.h"
#include "freertos/event_groups.h"
#include "freertos/queue.h"
#include "freertos/task.h"
#include "mqtt_client.h"
#include "mixer_node.h"

#define BUTTON_DEBOUNCE_US INT64_C(50000)
#define STATUS_PERIOD_MS 5000
#define MQTT_CONNECTED_BIT BIT0

static const char *TAG = "mixer_node";
static QueueHandle_t s_button_queue;
static EventGroupHandle_t s_connection_events;
static esp_mqtt_client_handle_t s_mqtt_client;

/* Only this table changes between layouts; the same ISR and task serve both. */
typedef struct {
    gpio_num_t gpio;
    const char *mode;
} button_config_t;

static const button_config_t s_buttons[] = {
#if defined(CONFIG_MIXER_BUTTON_LAYOUT_CYCLE)
    {CONFIG_MIXER_BUTTON_CYCLE_GPIO, "casual"},
#else
    {CONFIG_MIXER_BUTTON_CASUAL_GPIO, "casual"},
    {CONFIG_MIXER_BUTTON_WORKOUT_GPIO, "workout"},
    {CONFIG_MIXER_BUTTON_FOCUS_GPIO, "focus"},
    {CONFIG_MIXER_BUTTON_KARAOKE_GPIO, "karaoke"},
#endif
};
#define BUTTON_COUNT (sizeof(s_buttons) / sizeof(s_buttons[0]))

#if defined(CONFIG_MIXER_BUTTON_LAYOUT_CYCLE)
static const char *s_cycle_modes[] = {"casual", "workout", "focus", "karaoke"};
#endif

/* Ask MQTT's own task to send a message; do not wait on network I/O here. */
static void publish_message(const char *topic, const char *payload, int qos, int retain)
{
    int message_id = esp_mqtt_client_enqueue(
        s_mqtt_client, topic, payload, 0, qos, retain, true);
    if (message_id < 0) {
        ESP_LOGE(TAG, "Publish failed: topic=%s payload=%s result=%d",
                 topic, payload, message_id);
    } else {
        ESP_LOGI(TAG, "Publish queued: topic=%s payload=%s qos=%d retain=%d id=%d",
                 topic, payload, qos, retain, message_id);
    }
}

/* Interrupt work is limited to queuing the pin and waking the receiving task. */
static void button_isr(void *arg)
{
    int pin = (int)(intptr_t)arg;
    BaseType_t task_woken = pdFALSE;
    xQueueSendFromISR(s_button_queue, &pin, &task_woken);
    if (task_woken == pdTRUE) {
        portYIELD_FROM_ISR();
    }
}

/* Debounce each pin independently, select a mode, and publish from task context. */
static void button_task(void *arg)
{
    (void)arg;
    int64_t last_press_us[BUTTON_COUNT] = {0};
    bool has_previous_press[BUTTON_COUNT] = {false};
#if defined(CONFIG_MIXER_BUTTON_LAYOUT_CYCLE)
    size_t cycle_index = 0;  /* Start at casual, so the first press selects workout. */
#endif

    for (;;) {
        int pin;
        if (xQueueReceive(s_button_queue, &pin, portMAX_DELAY) != pdTRUE) {
            continue;
        }
        for (size_t index = 0; index < BUTTON_COUNT; index++) {
            if (s_buttons[index].gpio != pin) {
                continue;
            }
            int64_t now = esp_timer_get_time();
            if (has_previous_press[index] &&
                now - last_press_us[index] < BUTTON_DEBOUNCE_US) {
                break;
            }
            /* Discard stale edges if the button is no longer held low. */
            if (gpio_get_level(s_buttons[index].gpio) != 0) {
                break;
            }
            last_press_us[index] = now;
            has_previous_press[index] = true;

            const char *mode = s_buttons[index].mode;
#if defined(CONFIG_MIXER_BUTTON_LAYOUT_CYCLE)
            cycle_index = (cycle_index + 1) % (sizeof(s_cycle_modes) / sizeof(s_cycle_modes[0]));
            mode = s_cycle_modes[cycle_index];
#endif
            ESP_LOGI(TAG, "Button press: pin=%d mode=%s", pin, mode);
            publish_message("context/mode", mode, 1, 1);
            break;
        }
    }
}

/* Install pull-up inputs and falling-edge handlers after the queue exists. */
static void buttons_init(void)
{
    uint64_t pin_mask = 0;
    for (size_t index = 0; index < BUTTON_COUNT; index++) {
        int pin = s_buttons[index].gpio;
        if (!GPIO_IS_VALID_GPIO(pin)) {
            ESP_LOGE(TAG, "Invalid button GPIO: %d", pin);
            ESP_ERROR_CHECK(ESP_ERR_INVALID_ARG);
        }
        uint64_t pin_bit = UINT64_C(1) << pin;
        if ((pin_mask & pin_bit) != 0) {
            ESP_LOGE(TAG, "Duplicate button GPIO: %d", pin);
            ESP_ERROR_CHECK(ESP_ERR_INVALID_ARG);
        }
        pin_mask |= pin_bit;
    }
    s_button_queue = xQueueCreate(32, sizeof(int));
    ESP_ERROR_CHECK(s_button_queue != NULL ? ESP_OK : ESP_ERR_NO_MEM);
    gpio_config_t config = {
        .pin_bit_mask = pin_mask,
        .mode = GPIO_MODE_INPUT,
        .pull_up_en = GPIO_PULLUP_ENABLE,
        .pull_down_en = GPIO_PULLDOWN_DISABLE,
        .intr_type = GPIO_INTR_NEGEDGE,
    };
    ESP_ERROR_CHECK(gpio_config(&config));
    /* Let the pull-ups settle before checking the released (high) level.
     * These are current input levels, not the strapping levels latched at reset. */
    vTaskDelay(pdMS_TO_TICKS(20));
    for (size_t index = 0; index < BUTTON_COUNT; index++) {
        int pin = s_buttons[index].gpio;
        int level = gpio_get_level(s_buttons[index].gpio);
        ESP_LOGI(TAG, "Button startup: pin=%d mode=%s level=%d (%s)",
                 pin, s_buttons[index].mode, level, level ? "released" : "LOW");
        if (pin == GPIO_NUM_46) {
            ESP_LOGI(TAG, "GPIO46 is a strapping pin; its reset level was sampled before input setup");
        }
        /* A level alone cannot distinguish a held button from a wiring fault. */
        if (level == 0) {
            ESP_LOGW(TAG, "Button GPIO%d reads LOW at startup; if no button is pressed, check wiring and pull-up", pin);
        }
    }
    /* Without ESP_INTR_FLAG_IRAM, this small handler does not need IRAM_ATTR. */
    ESP_ERROR_CHECK(gpio_install_isr_service(0));
    BaseType_t created = xTaskCreate(button_task, "mixer_buttons", 4096, NULL, 5, NULL);
    ESP_ERROR_CHECK(created == pdPASS ? ESP_OK : ESP_ERR_NO_MEM);
    for (size_t index = 0; index < BUTTON_COUNT; index++) {
        ESP_ERROR_CHECK(gpio_isr_handler_add(
            s_buttons[index].gpio, button_isr, (void *)(intptr_t)s_buttons[index].gpio));
        ESP_LOGI(TAG, "Button ready: pin=%d mode=%s",
                 (int)s_buttons[index].gpio, s_buttons[index].mode);
    }
}

/* Sample the current access point every five seconds, only while connected. */
static void status_task(void *arg)
{
    (void)arg;
    TickType_t last_wake = xTaskGetTickCount();
    for (;;) {
        xTaskDelayUntil(&last_wake, pdMS_TO_TICKS(STATUS_PERIOD_MS));
        if ((xEventGroupGetBits(s_connection_events) & MQTT_CONNECTED_BIT) == 0) {
            continue;
        }
        wifi_ap_record_t access_point;
        esp_err_t result = esp_wifi_sta_get_ap_info(&access_point);
        if (result != ESP_OK) {
            ESP_LOGW(TAG, "Cannot read RSSI while WiFi is disconnected");
            continue;
        }
        char payload[32];
        int length = snprintf(payload, sizeof(payload), "{\"rssi\":%d}", access_point.rssi);
        if (length > 0 && (size_t)length < sizeof(payload)) {
            publish_message("device/status", payload, 0, 0);
        }
    }
}

/* MQTT events run in task context; re-subscribe whenever the broker reconnects. */
static void mqtt_event_handler(void *arg, esp_event_base_t base, int32_t event_id, void *event_data)
{
    (void)arg;
    (void)base;
    esp_mqtt_event_handle_t event = event_data;
    static bool logging_device_command = false;
    switch ((esp_mqtt_event_id_t)event_id) {
    case MQTT_EVENT_CONNECTED: {
        xEventGroupSetBits(s_connection_events, MQTT_CONNECTED_BIT);
        ESP_LOGI(TAG, "MQTT connected");
        int message_id = esp_mqtt_client_subscribe(event->client, "device/cmd", 1);
        if (message_id < 0) {
            ESP_LOGE(TAG, "device/cmd subscribe failed: %d", message_id);
        } else {
            ESP_LOGI(TAG, "device/cmd subscribe requested: id=%d", message_id);
        }
        break;
    }
    case MQTT_EVENT_DISCONNECTED:
        xEventGroupClearBits(s_connection_events, MQTT_CONNECTED_BIT);
        logging_device_command = false;
        ESP_LOGW(TAG, "MQTT disconnected; automatic reconnect enabled");
        break;
    case MQTT_EVENT_SUBSCRIBED:
        ESP_LOGI(TAG, "MQTT subscription acknowledged: id=%d", event->msg_id);
        break;
    case MQTT_EVENT_PUBLISHED:
        ESP_LOGI(TAG, "Publish acknowledged: id=%d", event->msg_id);
        break;
    case MQTT_EVENT_DATA:
        /* Topic/data are length-delimited, not necessarily null-terminated.
         * The topic may appear only on the first fragment of a larger message. */
        if (event->current_data_offset == 0) {
            logging_device_command = event->topic != NULL &&
                event->topic_len == (int)strlen("device/cmd") &&
                memcmp(event->topic, "device/cmd", strlen("device/cmd")) == 0;
        }
        if (logging_device_command) {
            ESP_LOGI(TAG, "device/cmd offset=%d total=%d: %.*s",
                     event->current_data_offset, event->total_data_len,
                     event->data_len, event->data != NULL ? event->data : "");
        }
        break;
    case MQTT_EVENT_ERROR:
        ESP_LOGE(TAG, "MQTT error; check the broker URI and network");
        break;
    default:
        break;
    }
}

/* Called once after WiFi obtains an IP address; SDK config retains the URI. */
void mixer_node_start(void)
{
    s_connection_events = xEventGroupCreate();
    ESP_ERROR_CHECK(s_connection_events != NULL ? ESP_OK : ESP_ERR_NO_MEM);
    const esp_mqtt_client_config_t config = {
        .broker.address.uri = CONFIG_MIXER_MQTT_BROKER_URI,
        .network.reconnect_timeout_ms = 5000,
        .network.disable_auto_reconnect = false,
    };
    s_mqtt_client = esp_mqtt_client_init(&config);
    ESP_ERROR_CHECK(s_mqtt_client != NULL ? ESP_OK : ESP_ERR_NO_MEM);
    ESP_ERROR_CHECK(esp_mqtt_client_register_event(
        s_mqtt_client, ESP_EVENT_ANY_ID, mqtt_event_handler, NULL));
    ESP_ERROR_CHECK(esp_mqtt_client_start(s_mqtt_client));
    buttons_init();
    BaseType_t created = xTaskCreate(status_task, "mixer_status", 4096, NULL, 4, NULL);
    ESP_ERROR_CHECK(created == pdPASS ? ESP_OK : ESP_ERR_NO_MEM);
}
