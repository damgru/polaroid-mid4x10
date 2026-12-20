# ARM32 userspace build. The RK3126 loader uses a separate legacy image flow.
TARGET_ARCH := arm
TARGET_ARCH_VARIANT := armv7-a-neon
TARGET_CPU_VARIANT := cortex-a7
TARGET_CPU_ABI := armeabi-v7a
TARGET_CPU_ABI2 := armeabi
TARGET_NO_BOOTLOADER := true
TARGET_NO_KERNEL := true
TARGET_NO_RECOVERY := true

# Stock has one 2 GiB system partition and no separate vendor or super.
TARGET_USERIMAGES_USE_EXT4 := true
# External SD only. Make /metadata available after switch_root.
BOARD_USES_METADATA_PARTITION := true
BOARD_SYSTEMIMAGE_FILE_SYSTEM_TYPE := ext4
BOARD_SYSTEMIMAGE_PARTITION_SIZE := 2147483648
BOARD_EXT4_SHARE_DUP_BLOCKS := true
TARGET_COPY_OUT_VENDOR := system/vendor
TARGET_COPY_OUT_PRODUCT := system/product
TARGET_COPY_OUT_SYSTEM_EXT := system/system_ext
TARGET_SCREEN_DENSITY := 160

BOARD_VENDOR_SEPOLICY_DIRS += device/polaroid/mid4x10/sepolicy/vendor
SYSTEM_EXT_PRIVATE_SEPOLICY_DIRS += device/polaroid/mid4x10/sepolicy/system_ext

BOARD_WPA_SUPPLICANT_DRIVER := NL80211
# mid4x10-wifi.rc owns the single AIDL service and data directories.
WIFI_HIDL_UNIFIED_SUPPLICANT_SERVICE_RC_ENTRY := false

ifeq ($(TARGET_PRODUCT),polaroid_mid4x10_vm)
ifneq ($(TARGET_BUILD_VARIANT),userdebug)
$(error The MID4X10 VM product is for disposable userdebug guests only)
endif
BOARD_VENDOR_SEPOLICY_DIRS += device/polaroid/mid4x10/sepolicy/vm
SYSTEM_EXT_PRIVATE_SEPOLICY_DIRS += device/polaroid/mid4x10/sepolicy/vm_system_ext
endif
