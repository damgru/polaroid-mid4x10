// SPDX-License-Identifier: Apache-2.0
#pragma once

#include <memory>
#include <setjmp.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <jpeglib.h>
#include "../android/MidCameraJpeg.h"

struct BinderJpegError {
    jpeg_error_mgr base;
    jmp_buf jump;
};

static void binder_jpeg_error(j_common_ptr jpeg) {
    longjmp(reinterpret_cast<BinderJpegError*>(jpeg->err)->jump, 1);
}

// Keep both codec objects in the caller so their fields survive longjmp.
// Only trivial local objects may live across a libjpeg call in this function.
static bool decode_binder_jpeg(jpeg_decompress_struct* decoder, jpeg_compress_struct* reference,
                               BinderJpegError* error, const uint8_t* blob, size_t payload, int quality) {
    decoder->err = reference->err = jpeg_std_error(&error->base);
    error->base.error_exit = binder_jpeg_error;
    if (setjmp(error->jump)) return false;
    jpeg_create_compress(reference);
    jpeg_set_quality(reference, quality, TRUE);
    jpeg_create_decompress(decoder);
    jpeg_mem_src(decoder, blob, payload);
    if (jpeg_read_header(decoder, TRUE) != JPEG_HEADER_OK || decoder->image_width != 640 ||
        decoder->image_height != 480 || decoder->num_components != 3 ||
        decoder->jpeg_color_space != JCS_YCbCr || decoder->data_precision != 8 ||
        decoder->progressive_mode || decoder->arith_code || jpeg_has_multiple_scans(decoder))
        return false;
    for (int c = 0; c < 3; ++c) {
        const auto& component = decoder->comp_info[c];
        const int sampling = c == 0 ? 2 : 1;
        const int table = c == 0 ? 0 : 1;
        if (component.h_samp_factor != sampling || component.v_samp_factor != sampling ||
            component.quant_tbl_no != table || !decoder->quant_tbl_ptrs[table] ||
            !reference->quant_tbl_ptrs[table] ||
            memcmp(decoder->quant_tbl_ptrs[table]->quantval, reference->quant_tbl_ptrs[table]->quantval,
                   sizeof(JQUANT_TBL::quantval)) != 0)
            return false;
    }
    decoder->out_color_space = JCS_RGB;
    if (!jpeg_start_decompress(decoder) || decoder->output_width != 640 ||
        decoder->output_height != 480 || decoder->output_components != 3) return false;
    JSAMPLE pixels[640 * 3];
    JSAMPROW row = pixels;
    while (decoder->output_scanline < decoder->output_height) {
        if (jpeg_read_scanlines(decoder, &row, 1) != 1) return false;
    }
    return jpeg_finish_decompress(decoder) && !error->base.num_warnings &&
           decoder->src->bytes_in_buffer == 0;
}

static bool check_binder_jpeg(const uint8_t* blob, size_t capacity, size_t payload, int quality) {
    uint32_t footer[2];
    if (!blob || capacity != MID_CAMERA_JPEG_CAPACITY || payload < 4 ||
        payload > capacity - sizeof(footer) || quality < 1 || quality > 100) return false;
    memcpy(footer, blob + capacity - sizeof(footer), sizeof(footer));
    if (footer[0] != 0xff || footer[1] != payload || blob[0] != 0xff || blob[1] != 0xd8 ||
        blob[payload - 2] != 0xff || blob[payload - 1] != 0xd9) return false;

    jpeg_decompress_struct decoder{};
    jpeg_compress_struct reference{};
    BinderJpegError error{};
    bool ok = decode_binder_jpeg(&decoder, &reference, &error, blob, payload, quality);
    jpeg_destroy_decompress(&decoder);
    jpeg_destroy_compress(&reference);
    return ok;
}

// The probe and HAL use the same deterministic libjpeg encoder. Re-encode
// the independently checked NV12 pixels to catch a stale or mismatched
// sensor slot even when its JPEG dimensions and quantization are correct.
static inline bool matches_binder_preview(const uint8_t* blob, size_t payload, int quality,
                                          const uint8_t* y, size_t ys, const uint8_t* uv, size_t cs) {
    auto reference = std::make_unique<uint8_t[]>(MID_CAMERA_JPEG_CAPACITY);
    size_t bytes = mid_camera_jpeg(y, ys * 479 + 640, ys, uv, cs * 239 + 640, cs, 0, quality,
                                   reference.get(), MID_CAMERA_JPEG_CAPACITY);
    return bytes && bytes == payload && !memcmp(blob, reference.get(), bytes);
}
