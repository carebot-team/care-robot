idf_component_register(
    SRCS "main.c" "ch422g.c" "lcd_panel.c" "lvgl_port.c" "test_pattern.c"
         "../face/face_ui.c" "../face/robot_eyes.c" "../face/robot_fx.c"
    INCLUDE_DIRS "." "../face"
    PRIV_REQUIRES esp_lcd esp_driver_i2c esp_timer lvgl)
