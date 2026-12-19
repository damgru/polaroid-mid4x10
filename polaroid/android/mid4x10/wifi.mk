# Station mode only. WifiNative defaults to wlan0 without a vendor IWifi HAL.
PRODUCT_PACKAGES += wpa_supplicant
PRODUCT_COPY_FILES += \
    frameworks/native/data/etc/android.hardware.wifi.xml:$(TARGET_COPY_OUT_VENDOR)/etc/permissions/android.hardware.wifi.xml \
    device/polaroid/mid4x10/mid4x10-wifi.rc:$(TARGET_COPY_OUT_VENDOR)/etc/init/mid4x10-wifi.rc \
    device/polaroid/mid4x10/wpa_supplicant.conf:$(TARGET_COPY_OUT_VENDOR)/etc/wifi/wpa_supplicant.conf
