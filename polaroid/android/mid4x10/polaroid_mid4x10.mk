# Android 17 ARMv7 low-RAM tablet userspace, without telephony.
$(call inherit-product, $(SRC_TARGET_DIR)/product/go_defaults.mk)
$(call inherit-product, $(SRC_TARGET_DIR)/product/generic_no_telephony.mk)

# libvintf needs a device root before it will read the installed HAL fragments.
DEVICE_MANIFEST_FILE += device/polaroid/mid4x10/manifest.xml

PRODUCT_NAME := polaroid_mid4x10
PRODUCT_DEVICE := mid4x10
PRODUCT_MANUFACTURER := Polaroid
PRODUCT_BRAND := Polaroid
PRODUCT_MODEL := MIDB147PCE51.112
PRODUCT_CHARACTERISTICS := tablet
PRODUCT_AAPT_CONFIG := normal large mdpi
PRODUCT_AAPT_PREF_CONFIG := mdpi

# Soong sets this only for user builds. Require host approval on debug builds too.
ifneq ($(TARGET_BUILD_VARIANT),user)
PRODUCT_SYSTEM_PROPERTIES += ro.adb.secure=1
endif

# Leave signed APEX packages on read-only system instead of expanding on SD.
PRODUCT_COMPRESSED_APEX := false

# Keep dexpreopt aligned with the Android SD kernel on 32-bit ARM.
PRODUCT_ENABLE_UFFD_GC := true

# mediaswcodec publishes IComponentStore/software through AIDL. The
# default HIDL client cannot discover it on this Android 17 product.
PRODUCT_VENDOR_PROPERTIES += media.c2.hal.selection=aidl

# Go omits the widget service used by Launcher3's search provider.
PRODUCT_COPY_FILES += \
    frameworks/native/data/etc/android.software.app_widgets.xml:$(TARGET_COPY_OUT_VENDOR)/etc/permissions/android.software.app_widgets.xml

# Parse after the base service in /system/etc/init/prng_seeder.rc.
PRODUCT_COPY_FILES += device/polaroid/mid4x10/mid4x10-prng.rc:$(TARGET_COPY_OUT_SYSTEM_EXT)/etc/init/mid4x10-prng.rc

# Activate swap before boot completion, independently of the data partition.
PRODUCT_COPY_FILES += \
    device/polaroid/mid4x10/fstab.mid4x10.zram:$(TARGET_COPY_OUT_SYSTEM)/etc/fstab.mid4x10.zram \
    device/polaroid/mid4x10/mid4x10-zram.rc:$(TARGET_COPY_OUT_SYSTEM)/etc/init/mid4x10-zram.rc

# External test media only. The legacy ramdisk is assembled separately.
# Keep vold from trimming the slow emulated SD card during VM startup.
ifeq ($(TARGET_PRODUCT),polaroid_mid4x10_vm)
PRODUCT_COPY_FILES += device/polaroid/mid4x10/fstab.mid4x10.vm:$(TARGET_COPY_OUT_SYSTEM)/etc/fstab.mid4x10
else
PRODUCT_COPY_FILES += device/polaroid/mid4x10/fstab.mid4x10:$(TARGET_COPY_OUT_SYSTEM)/etc/fstab.mid4x10
endif
PRODUCT_COPY_FILES += \
    device/polaroid/mid4x10/mid4x10-storage.rc:$(TARGET_COPY_OUT_SYSTEM)/etc/init/mid4x10-storage.rc

# Local builds can supply the checked ARM32 Mesa libraries after bootstrap.
$(call inherit-product-if-exists,device/polaroid/mid4x10/mesa/mesa.mk)
ifneq ($(wildcard device/polaroid/mid4x10/mesa/mesa.mk),)
# AIDL allocator and Mapper 5 serve framework clients. Mesa's CrOS buffer
# metadata path additionally loads gralloc.minigbm through libhardware.
PRODUCT_PACKAGES += \
    android.hardware.graphics.allocator-service.minigbm \
    mapper.minigbm \
    gralloc.minigbm \
    android.hardware.composer.hwc3-service.drm \
    surfaceflinger
PRODUCT_VENDOR_PROPERTIES += \
    ro.hardware.gralloc=minigbm \
    ro.opengles.version=131072
endif

$(call inherit-product,device/polaroid/mid4x10/audio.mk)
$(call inherit-product,device/polaroid/mid4x10/wifi.mk)
$(call inherit-product,device/polaroid/mid4x10/bluetooth.mk)
$(call inherit-product,device/polaroid/mid4x10/sensors.mk)
$(call inherit-product,device/polaroid/mid4x10/health.mk)

# HintManagerService requires AIDL IPower. The legacy power.default library
# does not publish this service. The reference HAL provides no RK3126 tuning.
PRODUCT_PACKAGES += android.hardware.power-service.example

# Mainline FunctionFS gadget, paired with the --usb kernel profile.
PRODUCT_COPY_FILES += \
    device/polaroid/mid4x10/mid4x10-usb.rc:$(TARGET_COPY_OUT_SYSTEM)/etc/init/mid4x10-usb.rc
DEVICE_PACKAGE_OVERLAYS += device/polaroid/mid4x10/overlay

# Optional local table for Silead reprobe after switch_root.
ifneq ($(wildcard vendor/polaroid/mid4x10/silead/midb147pce51.fw),)
PRODUCT_COPY_FILES += \
    vendor/polaroid/mid4x10/silead/midb147pce51.fw:$(TARGET_COPY_OUT_VENDOR)/firmware/silead/midb147pce51.fw
endif
