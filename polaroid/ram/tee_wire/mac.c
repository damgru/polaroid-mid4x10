// QEMU SharedSecret and KeyMint diagnostic. Called only inside the TA with a 32-byte key.
#include <tee_internal_api.h>

void agreement_clear(uint8_t *data, size_t length);

void agreement_clear(uint8_t *data, size_t length)
{
    TEE_MemFill(data, 0, length);
}

int agreement_mac(uint32_t output_len, const uint8_t *key, const uint8_t *data,
                  size_t length, uint8_t *output);

int agreement_mac(uint32_t output_len, const uint8_t *key, const uint8_t *data,
                  size_t length, uint8_t *output)
{
    TEE_ObjectHandle object = TEE_HANDLE_NULL;
    TEE_OperationHandle op = TEE_HANDLE_NULL;
    TEE_Attribute secret;
    uint8_t tag[32];
    size_t written = output_len;
    uint32_t type, algorithm;
    int ok = 0;

    if (!key || !data || !output || !length)
        return 0;
    if (output_len == 16 && length <= 256) {
        type = TEE_TYPE_AES;
        algorithm = TEE_ALG_AES_CMAC;
    } else if (output_len == 32 && length <= 1024) {
        type = TEE_TYPE_HMAC_SHA256;
        algorithm = TEE_ALG_HMAC_SHA256;
    } else {
        return 0;
    }

    if (TEE_AllocateTransientObject(type, 256, &object) != TEE_SUCCESS)
        return 0;
    TEE_InitRefAttribute(&secret, TEE_ATTR_SECRET_VALUE, key, 32);
    if (TEE_PopulateTransientObject(object, &secret, 1) != TEE_SUCCESS ||
        TEE_AllocateOperation(&op, algorithm, TEE_MODE_MAC, 256) != TEE_SUCCESS)
        goto free_object;
    if (TEE_SetOperationKey(op, object) == TEE_SUCCESS) {
        TEE_MACInit(op, NULL, 0);
        if (TEE_MACComputeFinal(op, data, length, tag, &written) == TEE_SUCCESS &&
            written == output_len) {
            TEE_MemMove(output, tag, written);
            ok = 1;
        }
        TEE_MemFill(tag, 0, sizeof(tag));
    }
    TEE_FreeOperation(op);
free_object:
    TEE_FreeTransientObject(object);
    return ok;
}
