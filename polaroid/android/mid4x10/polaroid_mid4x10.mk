# Android 17 ARMv7 low-RAM tablet userspace, without telephony.
$(call inherit-product, $(SRC_TARGET_DIR)/product/go_defaults.mk)
$(call inherit-product, $(SRC_TARGET_DIR)/product/generic_no_telephony.mk)

PRODUCT_NAME := polaroid_mid4x10
PRODUCT_DEVICE := mid4x10
PRODUCT_MANUFACTURER := Polaroid
PRODUCT_BRAND := Polaroid
PRODUCT_MODEL := MIDB147PCE51.112
PRODUCT_CHARACTERISTICS := tablet
PRODUCT_AAPT_CONFIG := normal large mdpi
PRODUCT_AAPT_PREF_CONFIG := mdpi
