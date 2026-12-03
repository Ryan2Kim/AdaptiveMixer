idf_component_register(
    SRCS "station_example_main.c" "mixer_node.c"
    PRIV_REQUIRES esp_wifi nvs_flash esp_netif esp_event esp_driver_gpio esp_timer mqtt freertos
    INCLUDE_DIRS "."
)
