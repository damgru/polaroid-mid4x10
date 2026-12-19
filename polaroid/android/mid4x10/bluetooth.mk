# Linux serdev owns the RTL8723BS H5 UART. AIDL uses the kernel HCI user channel.
PRODUCT_PACKAGES += android.hardware.bluetooth-service.default
PRODUCT_COPY_FILES += \
    frameworks/native/data/etc/android.hardware.bluetooth.xml:$(TARGET_COPY_OUT_VENDOR)/etc/permissions/android.hardware.bluetooth.xml \
    frameworks/native/data/etc/android.hardware.bluetooth_le.xml:$(TARGET_COPY_OUT_VENDOR)/etc/permissions/android.hardware.bluetooth_le.xml \
    device/polaroid/mid4x10/ueventd.rc:$(TARGET_COPY_OUT_VENDOR)/etc/ueventd.rc

# Tablet profiles. Bluetooth audio is supplied by the existing AIDL audio APEX.
PRODUCT_PRODUCT_PROPERTIES += \
    bluetooth.profile.a2dp.source.enabled=true \
    bluetooth.profile.avrcp.target.enabled=true \
    bluetooth.profile.gatt.enabled=true \
    bluetooth.profile.hid.host.enabled=true \
    bluetooth.profile.opp.enabled=true

# Optional private input directory prepared by rtl_vq0.py, outside the fork.
ifneq ($(wildcard vendor/polaroid/mid4x10/rtl_bt),)
PRODUCT_COPY_FILES += \
    vendor/polaroid/mid4x10/rtl_bt/rtl8723bs_VQ0_fw:$(TARGET_COPY_OUT_VENDOR)/firmware/rtl_bt/rtl8723bs_fw.bin \
    vendor/polaroid/mid4x10/rtl_bt/rtl8723bs_VQ0_config:$(TARGET_COPY_OUT_VENDOR)/firmware/rtl_bt/rtl8723bs_config.bin
endif
