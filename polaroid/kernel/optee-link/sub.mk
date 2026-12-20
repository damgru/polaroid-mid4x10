global-incdirs-y += .
srcs-y += main.c core_pos_a32.S

ifneq ($(filter virtsplit virtrkram virtrkdual,$(PLATFORM_FLAVOR)),)
# Keep the Rockchip interrupt implementation and replace only the console.
cflags-main.c-y += -Dplat_console_init=unused_rockchip_console
srcs-y += virt_console.c
endif

ifeq ($(PLATFORM_FLAVOR),virtrkdual)
srcs-y += virt_psci.c
endif
