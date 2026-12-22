idf_component_register(
    SRCS "main.c" "ch422g.c" "lcd_panel.c" "test_pattern.c"
    INCLUDE_DIRS "."
    PRIV_REQUIRES esp_lcd esp_driver_i2c esp_timer)
