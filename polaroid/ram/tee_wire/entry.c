// QEMU-only serialization test, with a private test UUID and boot-scoped signing.
#include <tee_internal_api.h>
#include <trace.h>
#include <pta_system.h>

// The boot-scoped TA serializes invocations. Report success only when
// the system PTA accepted this invocation's Android entropy contribution.
static bool entropy_accepted;
void feed_entropy(const uint8_t *bytes, size_t length);

void feed_entropy(const uint8_t *bytes, size_t length)
{
    const TEE_UUID uuid = PTA_SYSTEM_UUID;
    TEE_TASessionHandle session = TEE_HANDLE_NULL;
    TEE_Param args[4] = {0};
    uint32_t origin = 0;
    if (length != 64 || TEE_OpenTASession(&uuid, TEE_TIMEOUT_INFINITE, 0,
                                         args, &session, &origin) != TEE_SUCCESS)
        return;
    uint32_t types = TEE_PARAM_TYPES(TEE_PARAM_TYPE_MEMREF_INPUT, TEE_PARAM_TYPE_NONE,
                                     TEE_PARAM_TYPE_NONE, TEE_PARAM_TYPE_NONE);
    // The pinned OP-TEE Fortuna provider consumes at most 32 bytes per event.
    // Send both halves separately, and fail the request if either call fails.
    size_t offset = 0;
    for (; offset < length; offset += 32) {
        args[0].memref.buffer = (void *)(bytes + offset);
        args[0].memref.size = 32;
        if (TEE_InvokeTACommand(session, TEE_TIMEOUT_INFINITE, PTA_SYSTEM_ADD_RNG_ENTROPY,
                                types, args, &origin) != TEE_SUCCESS)
            break;
    }
    entropy_accepted = offset == length;
    TEE_CloseTASession(session);
}

extern size_t wire_probe(const uint8_t *input, uint8_t *output);

extern void *session_new(void);
extern void session_drop(void *ctx);
extern size_t dispatch(void *ctx, const uint8_t *input, size_t length, uint8_t *output);

#ifdef MID4X10_BOOT_STATE
extern int check_ended(void *ctx);
extern void signer_drop(void);
extern void signer_complete(bool created);
extern size_t dispatch_key(void *ctx, const uint8_t *input, size_t length, uint8_t *output,
                           size_t capacity);

static TEE_Result key_request(void *ctx, bool large, uint32_t types, TEE_Param params[4])
{
    // After the first import, operations can include decryption as well
    // as signing. Keep the existing pre-import markers for boot probes.
    static bool imported;
    uint8_t input[1024], output[2048];
    const size_t capacity = large ? 2048 : 1024;
    if (types != TEE_PARAM_TYPES(TEE_PARAM_TYPE_MEMREF_INPUT, TEE_PARAM_TYPE_MEMREF_OUTPUT,
                                 TEE_PARAM_TYPE_NONE, TEE_PARAM_TYPE_NONE) ||
        !params[0].memref.buffer || !params[1].memref.buffer ||
        params[0].memref.size < 3 || params[0].memref.size > capacity / 2 ||
        params[1].memref.size != capacity)
        return TEE_ERROR_BAD_PARAMETERS;
    size_t len = params[0].memref.size;
    TEE_MemMove(input, params[0].memref.buffer, len);
    size_t size = dispatch_key(ctx, input, len, output, capacity);
    TEE_MemFill(input, 0, sizeof(input));

    // Only the operation code from AOSP's successful response, never a
    // request parameter, handle, keyblob or signature.
    const uint8_t success[] = {0, 0x82, 0, 0x81, 0x82};
    bool accepted = size >= 7 && size <= capacity && !TEE_MemCompare(output, success, sizeof(success));
    signer_complete(accepted && large && output[5] == 0x13);
    if (size < 4 || size > capacity)
        return TEE_ERROR_BAD_PARAMETERS;
    if (accepted) {
        if (output[5] == 0x13) {
            if (large)
                IMSG("MID4X10 odsign RSA certificate generated");
            else
                IMSG("MID4X10 boot HMAC generated");
        } else if (output[5] == 0x14) {
            imported = true;
            IMSG("MID4X10 AES protector imported");
        } else if (output[5] == 0x18 && output[6] == 0x1a)
            IMSG("MID4X10 %s begin", imported ? "operation" : "boot signing");
        else if (output[5] == 0x18 && output[6] == 0x33)
            IMSG("MID4X10 %s finish", imported ? "operation" : "boot signing");
    }
    TEE_MemMove(params[1].memref.buffer, output, size);
    TEE_MemFill(output, 0, sizeof(output));
    params[1].memref.size = size;
    return TEE_SUCCESS;
}

static void *boot_state;
#endif

TEE_Result TA_CreateEntryPoint(void)
{
#ifdef MID4X10_BOOT_STATE
    boot_state = session_new();
    if (!boot_state)
        return TEE_ERROR_OUT_OF_MEMORY;
#endif
    return TEE_SUCCESS;
}

void TA_DestroyEntryPoint(void)
{
#ifdef MID4X10_BOOT_STATE
    signer_drop();
    session_drop(boot_state);
    boot_state = NULL;
#endif
}

TEE_Result TA_OpenSessionEntryPoint(uint32_t types, TEE_Param params[4], void **ctx)
{
    (void)params;
    if (types)
        return TEE_ERROR_BAD_PARAMETERS;
#ifdef MID4X10_BOOT_STATE
    *ctx = boot_state;
#else
    *ctx = session_new();
#endif
    return *ctx ? TEE_SUCCESS : TEE_ERROR_OUT_OF_MEMORY;
}

void TA_CloseSessionEntryPoint(void *ctx)
{
#ifdef MID4X10_BOOT_STATE
    (void)ctx;
#else
    session_drop(ctx);
#endif
}

TEE_Result TA_InvokeCommandEntryPoint(void *ctx, uint32_t cmd, uint32_t types, TEE_Param params[4])
{
#ifdef MID4X10_BOOT_STATE
    if (cmd == 3 || cmd == 4)
        return key_request(ctx, cmd == 4, types, params);
    if (cmd == 2 && !types) {
        int ended = check_ended(ctx);
        if (ended < 0)
            return TEE_ERROR_GENERIC;
        if (ended)
            IMSG("MID4X10 KeyMint confirmed early boot ended");
        return ended ? TEE_SUCCESS : TEE_ERROR_BAD_STATE;
    }
#endif
    uint8_t input[69], output[64];
    if (cmd > 1 || types != TEE_PARAM_TYPES(TEE_PARAM_TYPE_MEMREF_INPUT, TEE_PARAM_TYPE_MEMREF_OUTPUT,
                                        TEE_PARAM_TYPE_NONE, TEE_PARAM_TYPE_NONE))
        return TEE_ERROR_BAD_PARAMETERS;
    size_t length = params[0].memref.size;
    bool extended = length == 41 || length == 45 || length == sizeof(input);
    if ((length != 3 && !(cmd == 1 && (length == 4 || extended))) || !params[0].memref.buffer)
        return TEE_ERROR_BAD_PARAMETERS;

    TEE_MemMove(input, params[0].memref.buffer, length);
    // A state transition must never run for a failed output-buffer check.
    if (extended || (cmd == 1 && length == 4 && input[2] == 0x1c)) {
#ifndef MID4X10_BOOT_STATE
        return TEE_ERROR_BAD_PARAMETERS;
#else
        if (!params[1].memref.buffer || params[1].memref.size != sizeof(output))
            return TEE_ERROR_BAD_PARAMETERS;
#endif
    }
    entropy_accepted = false;
    size_t size = cmd ? dispatch(ctx, input, length, output) : wire_probe(input, output);
    if (length == sizeof(input)) {
        TEE_MemFill(input, 0, sizeof(input));
        if (size && !entropy_accepted)
            return TEE_ERROR_GENERIC;
    }
    if (!size || size > sizeof(output))
        return TEE_ERROR_BAD_PARAMETERS;
    if (params[1].memref.size < size) {
        params[1].memref.size = size;
        return TEE_ERROR_SHORT_BUFFER;
    }
    if (!params[1].memref.buffer)
        return TEE_ERROR_BAD_PARAMETERS;
    TEE_MemMove(params[1].memref.buffer, output, size);
    const uint8_t module_hash[] = {0, 0x82, 0, 0x81, 0x82, 0x18, 0x91, 0x80};
    if (length == 45 && size == sizeof(module_hash) && !TEE_MemCompare(output, module_hash, size))
        IMSG("MID4X10 KeyMint accepted MODULE_HASH");
    const uint8_t agreed[] = {0, 0x82, 0, 0x81, 0x82, 0x18, 0x52, 0x81, 0x58, 32};
    if (length == 41 && size == sizeof(agreed) + 32 && !TEE_MemCompare(output, agreed, sizeof(agreed)))
        IMSG("MID4X10 SharedSecret single-participant check returned");
    params[1].memref.size = size;
    return TEE_SUCCESS;
}
