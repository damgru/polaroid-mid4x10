# SPDX-License-Identifier: GPL-2.0-only
ifeq ($(MID4X10_SNAPSHOT_ONLY),1)
obj-m := mid4x10_snapshot.o
else
obj-m := mid4x10_gpio.o
ifeq ($(MID4X10_TEST),1)
obj-m += mid4x10_gpio_test.o mid4x10_snapshot.o
endif
ifeq ($(CONFIG_POWER_SUPPLY),y)
obj-m += mid4x10_power.o
ifeq ($(MID4X10_TEST),1)
obj-m += mid4x10_power_test.o
obj-m += mid4x10_bus_test.o
endif
endif
ifneq ($(filter 1 true,$(MID4X10_CAMERA_GPIO)),)
obj-m += mid4x10_camera_gpio.o
ifeq ($(MID4X10_TEST),1)
obj-m += mid4x10_camera_gpio_test.o
endif
endif
endif
