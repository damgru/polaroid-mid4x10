// QEMU-only serialization test, with a private test UUID and no key operations.
#include <tee_internal_api.h>

extern size_t wire_probe(const uint8_t *input, uint8_t *output);

TEE_Result TA_CreateEntryPoint(void)
{
    return TEE_SUCCESS;
}

void TA_DestroyEntryPoint(void) {}

TEE_Result TA_OpenSessionEntryPoint(uint32_t types, TEE_Param params[4], void **ctx)
{
    (void)params;
    *ctx = NULL;
    return types == 0 ? TEE_SUCCESS : TEE_ERROR_BAD_PARAMETERS;
}

void TA_CloseSessionEntryPoint(void *ctx)
{
    (void)ctx;
}

TEE_Result TA_InvokeCommandEntryPoint(void *ctx, uint32_t cmd, uint32_t types, TEE_Param params[4])
{
    (void)ctx;
    uint8_t input[3], output[5];
    if (cmd || types != TEE_PARAM_TYPES(TEE_PARAM_TYPE_MEMREF_INPUT, TEE_PARAM_TYPE_MEMREF_OUTPUT,
                                        TEE_PARAM_TYPE_NONE, TEE_PARAM_TYPE_NONE) ||
        params[0].memref.size != sizeof(input) || !params[0].memref.buffer)
        return TEE_ERROR_BAD_PARAMETERS;

    TEE_MemMove(input, params[0].memref.buffer, sizeof(input));
    if (wire_probe(input, output) != sizeof(output))
        return TEE_ERROR_BAD_PARAMETERS;
    if (params[1].memref.size < sizeof(output)) {
        params[1].memref.size = sizeof(output);
        return TEE_ERROR_SHORT_BUFFER;
    }
    if (!params[1].memref.buffer)
        return TEE_ERROR_BAD_PARAMETERS;
    TEE_MemMove(params[1].memref.buffer, output, sizeof(output));
    params[1].memref.size = sizeof(output);
    return TEE_SUCCESS;
}
