# 얼굴 화면 PC 시뮬레이터 빌드 (Ubuntu/WSL, SDL2 필요)
#
#   make -j$(nproc)    빌드 (바뀐 파일만 다시 컴파일)
#   make run           빌드 후 실행
#   make clean         빌드 결과 지우기
#
# 이 폴더(sim/)에서 실행한다. 빌드 결과는 build/ 에 생기고 git 에는 들어가지 않는다.

CC        ?= gcc
BUILD_DIR := build
OBJ_DIR   := $(BUILD_DIR)/obj
BIN       := $(BUILD_DIR)/face_sim

# 소스: 얼굴 코드(../face) + 이 폴더의 main.c + LVGL 본체(lvgl/src)
FACE_DIR  := ../face
SRCS      := main.c $(wildcard $(FACE_DIR)/*.c) $(shell find lvgl/src -name '*.c')
OBJS      := $(patsubst %.c,$(OBJ_DIR)/%.o,$(subst ../,,$(SRCS)))

# lv_conf.h 는 이 폴더에 있다 (LVGL 이 ../../lv_conf.h 로 찾음)
CFLAGS    := -O0 -g -Wall -Wextra -Wno-unused-parameter -Wno-missing-field-initializers \
             -I. -Ilvgl -I$(FACE_DIR) $(shell pkg-config --cflags sdl2) -MMD -MP
LDLIBS    := $(shell pkg-config --libs sdl2) -lm

all: $(BIN)

$(BIN): $(OBJS)
	@mkdir -p $(dir $@)
	$(CC) -o $@ $^ $(LDLIBS)

# ../face/xxx.c → build/obj/face/xxx.o
$(OBJ_DIR)/face/%.o: $(FACE_DIR)/%.c lv_conf.h Makefile
	@mkdir -p $(dir $@)
	@echo "CC $<"
	@$(CC) $(CFLAGS) -c -o $@ $<

$(OBJ_DIR)/%.o: %.c lv_conf.h Makefile
	@mkdir -p $(dir $@)
	@echo "CC $<"
	@$(CC) $(CFLAGS) -c -o $@ $<

run: $(BIN)
	./$(BIN)

clean:
	rm -rf $(BUILD_DIR)

-include $(OBJS:.o=.d)

.PHONY: all run clean
