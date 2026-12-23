cmake_minimum_required(VERSION 3.16)

# LVGL은 시뮬레이터와 같은 서브모듈(v9.5.0)을 쓴다
set(EXTRA_COMPONENT_DIRS "${CMAKE_CURRENT_LIST_DIR}/sim/lvgl")

include($ENV{IDF_PATH}/tools/cmake/project.cmake)
project(mobi_face)
