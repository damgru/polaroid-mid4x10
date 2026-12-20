// QEMU KeyMint TA only. COSE carries the 16-byte tag after the ciphertext.
#include <tee_internal_api.h>

#define TAG_BYTES 16U
#define MAX_RECORD 4096U

int seal_gcm(uint32_t decrypt, const uint8_t *key, const uint8_t *nonce,
             const uint8_t *aad, size_t aad_len, const uint8_t *input,
             size_t input_len, uint8_t *output, size_t output_len);

int seal_gcm(uint32_t decrypt, const uint8_t *key, const uint8_t *nonce,
             const uint8_t *aad, size_t aad_len, const uint8_t *input,
             size_t input_len, uint8_t *output, size_t output_len)
{
    TEE_ObjectHandle object = TEE_HANDLE_NULL;
    TEE_OperationHandle op = TEE_HANDLE_NULL;
    TEE_Attribute secret;
    uint8_t tag[TAG_BYTES];
    size_t tag_len = sizeof(tag);
    size_t payload, written;
    int ok = 0;

    if (decrypt > 1 || !key || !nonce || (aad_len ? !aad : !decrypt) || aad_len > MAX_RECORD ||
        !input || !output || input_len <= (decrypt ? TAG_BYTES : 0))
        return 0;
    payload = input_len - (decrypt ? TAG_BYTES : 0);
    if (payload > MAX_RECORD || output_len != payload + (decrypt ? 0 : TAG_BYTES))
        return 0;

    if (TEE_AllocateTransientObject(TEE_TYPE_AES, 256, &object) != TEE_SUCCESS)
        return 0;
    TEE_InitRefAttribute(&secret, TEE_ATTR_SECRET_VALUE, key, 32);
    if (TEE_PopulateTransientObject(object, &secret, 1) != TEE_SUCCESS ||
        TEE_AllocateOperation(&op, TEE_ALG_AES_GCM,
                              decrypt ? TEE_MODE_DECRYPT : TEE_MODE_ENCRYPT,
                              256) != TEE_SUCCESS)
        goto free_object;

    if (TEE_SetOperationKey(op, object) != TEE_SUCCESS ||
        TEE_AEInit(op, nonce, 12, TAG_BYTES * 8, aad_len, payload) != TEE_SUCCESS)
        goto free_operation;
    if (aad_len)
        TEE_AEUpdateAAD(op, aad, aad_len);
    written = payload;
    if (decrypt) {
        // The GP API takes a mutable tag pointer. Keep Rust's input immutable.
        TEE_MemMove(tag, input + payload, sizeof(tag));
        ok = TEE_AEDecryptFinal(op, input, payload, output, &written, tag,
                                sizeof(tag)) == TEE_SUCCESS && written == payload;
    } else if (TEE_AEEncryptFinal(op, input, payload, output, &written, tag,
                                  &tag_len) == TEE_SUCCESS &&
               written == payload && tag_len == sizeof(tag)) {
        TEE_MemMove(output + written, tag, sizeof(tag));
        ok = 1;
    }
    // A failed decrypt may have already written unauthenticated data.
    if (!ok)
        TEE_MemFill(output, 0, output_len);
    TEE_MemFill(tag, 0, sizeof(tag));
free_operation:
    TEE_FreeOperation(op);
free_object:
    TEE_FreeTransientObject(object);
    return ok;
}
