// SPDX-License-Identifier: Apache-2.0
#include "MidCameraMetadata.h"

// Android HAL pixel formats BLOB, IMPLEMENTATION_DEFINED and YCbCr_420_888.
enum { BLOB = 33, PRIVATE = 34, YUV = 35, WIDTH = 640, HEIGHT = 480, CAPACITY = 512 * 1024 };

#define ADD(tag, type, ...) do { \
    const type values[] = {__VA_ARGS__}; \
    if (add_camera_metadata_entry(m, ANDROID_##tag, values, sizeof(values) / sizeof(type))) \
        goto fail; \
} while (0)

static camera_metadata_t *finish(camera_metadata_t *m)
{
    if (!sort_camera_metadata(m) && !validate_camera_metadata_structure(m, NULL))
        return m;
    free_camera_metadata(m);
    return NULL;
}

camera_metadata_t *mid_camera_characteristics(void)
{
    camera_metadata_t *m = allocate_camera_metadata(48, 1024);
    if (!m) return NULL;
    ADD(LENS_FACING, uint8_t, ANDROID_LENS_FACING_FRONT);
    ADD(SENSOR_ORIENTATION, int32_t, 0);
    ADD(SENSOR_INFO_PIXEL_ARRAY_SIZE, int32_t, WIDTH, HEIGHT);
    ADD(SENSOR_INFO_ACTIVE_ARRAY_SIZE, int32_t, 0, 0, WIDTH, HEIGHT);
    ADD(SENSOR_INFO_TIMESTAMP_SOURCE, uint8_t, ANDROID_SENSOR_INFO_TIMESTAMP_SOURCE_UNKNOWN);
    ADD(FLASH_INFO_AVAILABLE, uint8_t, ANDROID_FLASH_INFO_AVAILABLE_FALSE);
    ADD(LENS_INFO_MINIMUM_FOCUS_DISTANCE, float, 0.0f);
    ADD(CONTROL_AF_AVAILABLE_MODES, uint8_t, ANDROID_CONTROL_AF_MODE_OFF);
    ADD(SCALER_AVAILABLE_MAX_DIGITAL_ZOOM, float, 1.0f);
    ADD(SCALER_CROPPING_TYPE, uint8_t, ANDROID_SCALER_CROPPING_TYPE_CENTER_ONLY);
    ADD(SCALER_AVAILABLE_STREAM_CONFIGURATIONS, int32_t,
        PRIVATE, WIDTH, HEIGHT, ANDROID_SCALER_AVAILABLE_STREAM_CONFIGURATIONS_OUTPUT,
        YUV, WIDTH, HEIGHT, ANDROID_SCALER_AVAILABLE_STREAM_CONFIGURATIONS_OUTPUT,
        BLOB, WIDTH, HEIGHT, ANDROID_SCALER_AVAILABLE_STREAM_CONFIGURATIONS_OUTPUT);
    // Simulation targets only. GC0329 reference preview is 15 fps. Replace
    // both timing budgets with board measurements before HAL registration.
    const int64_t frame = 66666667;
    ADD(SCALER_AVAILABLE_MIN_FRAME_DURATIONS, int64_t,
        PRIVATE, WIDTH, HEIGHT, frame, YUV, WIDTH, HEIGHT, frame, BLOB, WIDTH, HEIGHT, frame);
    ADD(SCALER_AVAILABLE_STALL_DURATIONS, int64_t,
        PRIVATE, WIDTH, HEIGHT, 0, YUV, WIDTH, HEIGHT, 0, BLOB, WIDTH, HEIGHT, 2 * frame);
    ADD(JPEG_MAX_SIZE, int32_t, CAPACITY);
    ADD(JPEG_AVAILABLE_THUMBNAIL_SIZES, int32_t, 0, 0);
    ADD(REQUEST_MAX_NUM_OUTPUT_STREAMS, int32_t, 0, 1, 1);
    ADD(REQUEST_MAX_NUM_INPUT_STREAMS, int32_t, 0);
    ADD(REQUEST_PARTIAL_RESULT_COUNT, int32_t, 1);
    ADD(REQUEST_AVAILABLE_REQUEST_KEYS, int32_t, ANDROID_CONTROL_CAPTURE_INTENT,
        ANDROID_JPEG_QUALITY);
    ADD(REQUEST_AVAILABLE_RESULT_KEYS, int32_t, ANDROID_SENSOR_TIMESTAMP,
        ANDROID_JPEG_SIZE, ANDROID_JPEG_QUALITY);
    int32_t keys[48];
    size_t count = get_camera_metadata_entry_count(m);
    if (count >= sizeof(keys) / sizeof(keys[0])) goto fail;
    for (size_t i = 0; i < count; ++i) {
        camera_metadata_ro_entry_t e;
        if (get_camera_metadata_ro_entry(m, i, &e)) goto fail;
        keys[i] = e.tag;
    }
    keys[count] = ANDROID_REQUEST_AVAILABLE_CHARACTERISTICS_KEYS;
    if (add_camera_metadata_entry(m, ANDROID_REQUEST_AVAILABLE_CHARACTERISTICS_KEYS,
                                  keys, count + 1)) goto fail;
    return finish(m);
fail:
    free_camera_metadata(m);
    return NULL;
}

camera_metadata_t *mid_camera_request(int still)
{
    if (still != 0 && still != 1) return NULL;
    camera_metadata_t *m = allocate_camera_metadata(2, 0);
    if (!m) return NULL;
    ADD(CONTROL_CAPTURE_INTENT, uint8_t, still ? ANDROID_CONTROL_CAPTURE_INTENT_STILL_CAPTURE
                                              : ANDROID_CONTROL_CAPTURE_INTENT_PREVIEW);
    ADD(JPEG_QUALITY, uint8_t, 95);
    return finish(m);
fail:
    free_camera_metadata(m);
    return NULL;
}

// Accept the two templates above, including a caller-specified JPEG quality.
// This is deliberately scoped to the prototype, not a generic Camera2 parser.
int mid_camera_settings(const camera_metadata_t *m, size_t bytes, int *still, int *quality)
{
    if (!m || !still || !quality || bytes < calculate_camera_metadata_size(0, 0) ||
        validate_camera_metadata_structure(m, &bytes) || get_camera_metadata_size(m) != bytes ||
        get_camera_metadata_entry_count(m) != 2) return 0;
    camera_metadata_ro_entry_t intent, q;
    if (find_camera_metadata_ro_entry(m, ANDROID_CONTROL_CAPTURE_INTENT, &intent) ||
        find_camera_metadata_ro_entry(m, ANDROID_JPEG_QUALITY, &q) ||
        intent.type != TYPE_BYTE || q.type != TYPE_BYTE || intent.count != 1 || q.count != 1 ||
        (intent.data.u8[0] != ANDROID_CONTROL_CAPTURE_INTENT_PREVIEW &&
         intent.data.u8[0] != ANDROID_CONTROL_CAPTURE_INTENT_STILL_CAPTURE) ||
        !q.data.u8[0] || q.data.u8[0] > 100) return 0;
    *still = intent.data.u8[0] == ANDROID_CONTROL_CAPTURE_INTENT_STILL_CAPTURE;
    *quality = q.data.u8[0];
    return 1;
}

camera_metadata_t *mid_camera_result(int64_t timestamp_ns, int quality, size_t jpeg_bytes)
{
    if (timestamp_ns <= 0 || !jpeg_bytes || jpeg_bytes > CAPACITY - 8 ||
        quality < 1 || quality > 100) return NULL;
    camera_metadata_t *m = allocate_camera_metadata(3, 8);
    if (!m) return NULL;
    ADD(SENSOR_TIMESTAMP, int64_t, timestamp_ns);
    ADD(JPEG_SIZE, int32_t, (int32_t)jpeg_bytes);
    ADD(JPEG_QUALITY, uint8_t, quality);
    return finish(m);
fail:
    free_camera_metadata(m);
    return NULL;
}
