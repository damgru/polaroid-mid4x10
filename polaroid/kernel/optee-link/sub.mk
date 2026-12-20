global-incdirs-y += .
srcs-y += main.c core_pos_a32.S

ifeq ($(PLATFORM_FLAVOR),virtsplit)
# Keep the Rockchip interrupt implementation and replace only the console.
cflags-main.c-y += -Dplat_console_init=unused_rockchip_console
srcs-y += virt_console.c
endif
