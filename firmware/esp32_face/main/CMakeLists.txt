idf_component_register(
    SRCS "main.c" "board.c" "ch422g.c" "touch.c" "serial_frame.c" "serial_link.c" "lcd_panel.c" "lvgl_port.c" "test_pattern.c"
         "../face/face_ui.c" "../face/battery_alert.c" "../face/robot_eyes.c" "../face/robot_fx.c"
    INCLUDE_DIRS "." "../face"
    PRIV_REQUIRES esp_lcd esp_driver_gpio esp_driver_i2c esp_driver_uart esp_timer lvgl)
