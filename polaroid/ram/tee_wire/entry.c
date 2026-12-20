// QEMU-only serialization test, with a private test UUID and no key operations.
#include <tee_internal_api.h>

extern size_t wire_probe(const uint8_t *input, uint8_t *output);

extern void *session_new(void);
extern void session_drop(void *ctx);
extern size_t dispatch(void *ctx, const uint8_t *input, size_t length, uint8_t *output);

TEE_Result TA_CreateEntryPoint(void)
{
    return TEE_SUCCESS;
}

void TA_DestroyEntryPoint(void) {}

TEE_Result TA_OpenSessionEntryPoint(uint32_t types, TEE_Param params[4], void **ctx)
{
    (void)params;
    if (types)
        return TEE_ERROR_BAD_PARAMETERS;
    *ctx = session_new();
    return *ctx ? TEE_SUCCESS : TEE_ERROR_OUT_OF_MEMORY;
}

void TA_CloseSessionEntryPoint(void *ctx)
{
    session_drop(ctx);
}

TEE_Result TA_InvokeCommandEntryPoint(void *ctx, uint32_t cmd, uint32_t types, TEE_Param params[4])
{
    uint8_t input[4], output[64];
    if (cmd > 1 || types != TEE_PARAM_TYPES(TEE_PARAM_TYPE_MEMREF_INPUT, TEE_PARAM_TYPE_MEMREF_OUTPUT,
                                        TEE_PARAM_TYPE_NONE, TEE_PARAM_TYPE_NONE))
        return TEE_ERROR_BAD_PARAMETERS;
    size_t length = params[0].memref.size;
    if ((length != 3 && !(cmd == 1 && length == 4)) || !params[0].memref.buffer)
        return TEE_ERROR_BAD_PARAMETERS;

    TEE_MemMove(input, params[0].memref.buffer, length);
    size_t size = cmd ? dispatch(ctx, input, length, output) : wire_probe(input, output);
    if (!size || size > sizeof(output))
        return TEE_ERROR_BAD_PARAMETERS;
    if (params[1].memref.size < size) {
        params[1].memref.size = size;
        return TEE_ERROR_SHORT_BUFFER;
    }
    if (!params[1].memref.buffer)
        return TEE_ERROR_BAD_PARAMETERS;
    TEE_MemMove(params[1].memref.buffer, output, size);
    params[1].memref.size = size;
    return TEE_SUCCESS;
}
