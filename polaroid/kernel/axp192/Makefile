# SPDX-License-Identifier: GPL-2.0-only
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
