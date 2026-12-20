# Disposable QEMU guests only. These AOSP implementations lack an isolated TEE.
$(call inherit-product,device/polaroid/mid4x10/polaroid_mid4x10.mk)

PRODUCT_NAME := polaroid_mid4x10_vm
PRODUCT_MODEL := MID4X10 QEMU test
PRODUCT_PACKAGES_DEBUG += \
    com.android.hardware.keymint.rust_nonsecure \
    com.android.hardware.gatekeeper.nonsecure

# Match non-native Cuttlefish's wait budget for services such as netd.
PRODUCT_SYSTEM_PROPERTIES += ro.hw_timeout_multiplier=50

# Avoid blocking SystemUI on software shader compilation under ARM emulation.
PRODUCT_SYSTEM_PROPERTIES += service.sf.prime_shader_cache=0

# Set the minigbm debug environment before graphics services start.
PRODUCT_COPY_FILES += device/polaroid/mid4x10/mid4x10-vm-minigbm.rc:$(TARGET_COPY_OUT_SYSTEM)/etc/init/mid4x10-vm-minigbm.rc
