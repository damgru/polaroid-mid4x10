// QEMU only. Exercise native Android metadata packets at the camera boundary.
#include <stdio.h>
#include <stdlib.h>
#include "../android/MidCameraMetadata.h"

#define CHECK(test) do { if (!(test)) { \
    dprintf(1, "CIF metadata failure line %d: %s\n", __LINE__, #test); goto out; \
} } while (0)

static camera_metadata_t *compact(const camera_metadata_t *src)
{
    size_t bytes = get_camera_metadata_compact_size(src);
    void *buf = malloc(bytes);
    if (!buf || !copy_camera_metadata(buf, bytes, src) ||
        validate_camera_metadata_structure(buf, &bytes)) {
        free(buf);
        return NULL;
    }
    return buf;
}

static int check_request(int expected)
{
    int ok = 0, still = -1, quality = -1;
    camera_metadata_t *src = mid_camera_request(expected), *packet = NULL, *extra = NULL;
    camera_metadata_entry_t intent, jpeg;
    CHECK(src && (packet = compact(src)));
    size_t bytes = get_camera_metadata_size(packet);
    CHECK(mid_camera_settings(packet, bytes, &still, &quality));
    CHECK(still == expected && quality == 95);
    CHECK(!mid_camera_settings(packet, bytes - 1, &still, &quality));
    CHECK(!find_camera_metadata_entry(packet, ANDROID_CONTROL_CAPTURE_INTENT, &intent));
    CHECK(intent.type == TYPE_BYTE && intent.count == 1);
    uint8_t value = expected ? ANDROID_CONTROL_CAPTURE_INTENT_STILL_CAPTURE
                             : ANDROID_CONTROL_CAPTURE_INTENT_PREVIEW;
    CHECK(intent.data.u8[0] == value);
    intent.data.u8[0] = 255;
    CHECK(!mid_camera_settings(packet, bytes, &still, &quality));
    intent.data.u8[0] = value;

    CHECK(!find_camera_metadata_entry(packet, ANDROID_JPEG_QUALITY, &jpeg));
    CHECK(jpeg.type == TYPE_BYTE && jpeg.count == 1 && jpeg.data.u8[0] == 95);
    jpeg.data.u8[0] = 0;
    CHECK(!mid_camera_settings(packet, bytes, &still, &quality));
    jpeg.data.u8[0] = 101;
    CHECK(!mid_camera_settings(packet, bytes, &still, &quality));
    jpeg.data.u8[0] = 95;

    extra = allocate_camera_metadata(get_camera_metadata_entry_count(packet) + 1,
                                     get_camera_metadata_data_count(packet));
    CHECK(extra && !append_camera_metadata(extra, packet));
    CHECK(!add_camera_metadata_entry(extra, ANDROID_JPEG_QUALITY, jpeg.data.u8, 1));
    CHECK(!sort_camera_metadata(extra));
    CHECK(!mid_camera_settings(extra, get_camera_metadata_size(extra), &still, &quality));
    CHECK(!delete_camera_metadata_entry(packet, jpeg.index));
    CHECK(!mid_camera_settings(packet, bytes, &still, &quality));
    ok = 1;
out:
    free_camera_metadata(extra);
    free(packet);
    free_camera_metadata(src);
    return ok;
}

static int check_framework_request(void)
{
    int ok = 0, still = -1, quality = -1;
    camera_metadata_t *src = mid_camera_request(0), *m = allocate_camera_metadata(5, 8);
    camera_metadata_entry_t e;
    const int32_t ids[] = {0, 1};
    const uint8_t framing = ANDROID_CONTROL_AUTOFRAMING_OFF;
    const float zoom = 1.0f;
    CHECK(src && m && !append_camera_metadata(m, src));
    size_t bytes = get_camera_metadata_size(m);
    CHECK(!add_camera_metadata_entry(m, ANDROID_REQUEST_ID, ids, 1));
    CHECK(mid_camera_settings(m, bytes, &still, &quality));
    CHECK(!add_camera_metadata_entry(m, ANDROID_CONTROL_AUTOFRAMING, &framing, 1));
    CHECK(mid_camera_settings(m, bytes, &still, &quality));
    CHECK(!add_camera_metadata_entry(m, ANDROID_CONTROL_ZOOM_RATIO, &zoom, 1));
    CHECK(!sort_camera_metadata(m));
    CHECK(mid_camera_settings(m, bytes, &still, &quality));
    CHECK(!still && quality == 95);
    CHECK(!find_camera_metadata_entry(m, ANDROID_CONTROL_AUTOFRAMING, &e));
    e.data.u8[0] = ANDROID_CONTROL_AUTOFRAMING_AUTO;
    CHECK(!mid_camera_settings(m, bytes, &still, &quality));
    e.data.u8[0] = framing;
    CHECK(!find_camera_metadata_entry(m, ANDROID_CONTROL_ZOOM_RATIO, &e));
    e.data.f[0] = 2.0f;
    CHECK(!mid_camera_settings(m, bytes, &still, &quality));
    CHECK(!delete_camera_metadata_entry(m, e.index));
    CHECK(!add_camera_metadata_entry(m, ANDROID_REQUEST_ID, ids, 1));
    CHECK(!mid_camera_settings(m, bytes, &still, &quality));
    CHECK(!delete_camera_metadata_entry(m, get_camera_metadata_entry_count(m) - 1));
    CHECK(!add_camera_metadata_entry(m, ANDROID_SENSOR_ORIENTATION, ids, 1));
    CHECK(!mid_camera_settings(m, bytes, &still, &quality));
    CHECK(!delete_camera_metadata_entry(m, get_camera_metadata_entry_count(m) - 1));
    CHECK(!find_camera_metadata_entry(m, ANDROID_REQUEST_ID, &e));
    CHECK(!update_camera_metadata_entry(m, e.index, ids, 2, NULL));
    CHECK(!mid_camera_settings(m, bytes, &still, &quality));
    ok = 1;
out:
    free_camera_metadata(m);
    free_camera_metadata(src);
    return ok;
}

int camera_metadata_probe(void)
{
    int ok = 0, yuv = 0, blob = 0, preview = 0;
    camera_metadata_t *src = mid_camera_characteristics(), *packet = NULL;
    camera_metadata_ro_entry_t e;
    CHECK(src && (packet = compact(src)));
    CHECK(!find_camera_metadata_ro_entry(packet, ANDROID_LENS_FACING, &e));
    CHECK(e.type == TYPE_BYTE && e.count == 1 && e.data.u8[0] == ANDROID_LENS_FACING_FRONT);
    CHECK(!find_camera_metadata_ro_entry(packet, ANDROID_SENSOR_ORIENTATION, &e));
    CHECK(e.type == TYPE_INT32 && e.count == 1 && e.data.i32[0] == 0);
    CHECK(!find_camera_metadata_ro_entry(packet, ANDROID_REQUEST_AVAILABLE_CAPABILITIES, &e));
    CHECK(e.type == TYPE_BYTE && e.count == 0);
    CHECK(!find_camera_metadata_ro_entry(packet, ANDROID_SENSOR_INFO_PRE_CORRECTION_ACTIVE_ARRAY_SIZE, &e));
    CHECK(e.type == TYPE_INT32 && e.count == 4 && !e.data.i32[0] && !e.data.i32[1] &&
          e.data.i32[2] == 640 && e.data.i32[3] == 480);
    CHECK(!find_camera_metadata_ro_entry(packet, ANDROID_JPEG_MAX_SIZE, &e));
    CHECK(e.type == TYPE_INT32 && e.count == 1 && e.data.i32[0] == 512 * 1024);
    CHECK(!find_camera_metadata_ro_entry(packet, ANDROID_SCALER_AVAILABLE_STREAM_CONFIGURATIONS, &e));
    CHECK(e.type == TYPE_INT32 && e.count == 12);
    camera_metadata_ro_entry_t min, stall;
    CHECK(!find_camera_metadata_ro_entry(packet, ANDROID_SCALER_AVAILABLE_MIN_FRAME_DURATIONS, &min));
    CHECK(!find_camera_metadata_ro_entry(packet, ANDROID_SCALER_AVAILABLE_STALL_DURATIONS, &stall));
    CHECK(min.type == TYPE_INT64 && min.count == e.count);
    CHECK(stall.type == TYPE_INT64 && stall.count == e.count);
    for (size_t i = 0; i < e.count; i += 4) {
        const int32_t *s = e.data.i32 + i;
        if (s[1] != 640 || s[2] != 480 ||
            s[3] != ANDROID_SCALER_AVAILABLE_STREAM_CONFIGURATIONS_OUTPUT) continue;
        for (size_t j = 0; j < 3; ++j)
            CHECK(min.data.i64[i + j] == s[j] && stall.data.i64[i + j] == s[j]);
        CHECK(min.data.i64[i + 3] > 0);
        CHECK(s[0] == 33 ? stall.data.i64[i + 3] > 0 : stall.data.i64[i + 3] == 0);
        preview += s[0] == 34;
        yuv += s[0] == 35;
        blob += s[0] == 33;
    }
    CHECK(preview == 1 && yuv == 1 && blob == 1);
    CHECK(!mid_camera_request(2));
    CHECK(!mid_camera_result(0, 95, 512));
    CHECK(!mid_camera_result(1, 0, 512));
    CHECK(!mid_camera_result(1, 95, 0));
    CHECK(!mid_camera_result(1, 95, 512 * 1024 - 7));
    CHECK(check_request(0) && check_request(1) && check_framework_request());
    ok = 1;
out:
    free(packet);
    free_camera_metadata(src);
    return ok;
}

int camera_metadata_capture(const uint8_t *y, const uint8_t *uv, int is_422,
                            int64_t timestamp, int requested)
{
    extern int camera_jpeg_bytes(const uint8_t *, const uint8_t *, int, int);
    camera_metadata_t *request = mid_camera_request(1), *result = NULL;
    camera_metadata_entry_t q;
    camera_metadata_ro_entry_t e;
    int still, quality, ok = 0;
    CHECK(request && !find_camera_metadata_entry(request, ANDROID_JPEG_QUALITY, &q));
    q.data.u8[0] = requested;
    CHECK(mid_camera_settings(request, get_camera_metadata_size(request), &still, &quality));
    CHECK(still && quality == requested);
    int size = camera_jpeg_bytes(y, uv, is_422, quality);
    CHECK(size > 0);
    result = mid_camera_result(timestamp, quality, size);
    CHECK(result && !find_camera_metadata_ro_entry(result, ANDROID_SENSOR_TIMESTAMP, &e));
    CHECK(e.count == 1 && e.type == TYPE_INT64 && e.data.i64[0] == timestamp);
    CHECK(!find_camera_metadata_ro_entry(result, ANDROID_JPEG_SIZE, &e));
    CHECK(e.count == 1 && e.type == TYPE_INT32 && e.data.i32[0] == size);
    CHECK(!find_camera_metadata_ro_entry(result, ANDROID_JPEG_QUALITY, &e));
    CHECK(e.count == 1 && e.type == TYPE_BYTE && e.data.u8[0] == requested);
    ok = 1;
out:
    free_camera_metadata(request);
    free_camera_metadata(result);
    return ok;
}
