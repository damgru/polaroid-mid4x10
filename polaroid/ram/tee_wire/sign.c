// QEMU only. The single-instance TA serializes requests and owns this
// transient signing key until explicit deletion or TA shutdown.
#include <tee_internal_api.h>

#define RSA_BITS 2048U
#define RSA_BYTES (RSA_BITS / 8U)
#define ID_BYTES 32U
#define SHA256_BYTES 32U

static TEE_ObjectHandle signer = TEE_HANDLE_NULL;
static uint8_t signer_id[ID_BYTES];
static bool pending;

int signer_create(uint8_t *id, uint8_t *modulus);
int signer_sign(const uint8_t *id, const uint8_t *data, size_t len,
                uint8_t *signature);
void signer_drop(void);
void signer_complete(bool created);

void signer_drop(void)
{
    if (signer != TEE_HANDLE_NULL) {
        TEE_FreeTransientObject(signer);
        signer = TEE_HANDLE_NULL;
    }
    pending = false;
    TEE_MemFill(signer_id, 0, sizeof(signer_id));
}

// The TA serializes invocations. Roll back only a new handle from this
// invocation if AOSP failed to create the certificate or seal the keyblob.
void signer_complete(bool created)
{
    if (pending && !created)
        signer_drop();
    pending = false;
}

int signer_create(uint8_t *id, uint8_t *modulus)
{
    static const uint8_t exponent[] = { 0x01, 0x00, 0x01 };
    TEE_ObjectHandle key = TEE_HANDLE_NULL;
    TEE_Attribute attr;
    TEE_ObjectInfo info;
    size_t size = RSA_BYTES;

    // A second creation must not silently invalidate a live keyblob.
    if (!id || !modulus || signer != TEE_HANDLE_NULL)
        return 0;
    if (TEE_AllocateTransientObject(TEE_TYPE_RSA_KEYPAIR, RSA_BITS, &key) != TEE_SUCCESS)
        return 0;

    TEE_InitRefAttribute(&attr, TEE_ATTR_RSA_PUBLIC_EXPONENT, exponent, sizeof(exponent));
    if (TEE_RestrictObjectUsage1(key, TEE_USAGE_SIGN) != TEE_SUCCESS ||
        TEE_GenerateKey(key, RSA_BITS, &attr, 1) != TEE_SUCCESS ||
        TEE_GetObjectInfo1(key, &info) != TEE_SUCCESS ||
        info.objectUsage != TEE_USAGE_SIGN || info.objectSize != RSA_BITS ||
        TEE_GetObjectBufferAttribute(key, TEE_ATTR_RSA_MODULUS, modulus, &size) != TEE_SUCCESS ||
        size != RSA_BYTES || !(modulus[0] & 0x80)) {
        TEE_FreeTransientObject(key);
        return 0;
    }

    TEE_GenerateRandom(signer_id, sizeof(signer_id));
    signer = key;
    pending = true;
    TEE_MemMove(id, signer_id, sizeof(signer_id));
    return 1;
}

int signer_sign(const uint8_t *id, const uint8_t *data, size_t len,
                uint8_t *signature)
{
    TEE_OperationHandle op = TEE_HANDLE_NULL;
    uint8_t digest[SHA256_BYTES];
    size_t digest_len = sizeof(digest);
    size_t signature_len = RSA_BYTES;
    int ok = 0;

    if (!id || (!data && len) || len > 4096 || !signature ||
        signer == TEE_HANDLE_NULL || TEE_MemCompare(id, signer_id, ID_BYTES) != 0)
        return 0;

    if (TEE_AllocateOperation(&op, TEE_ALG_SHA256, TEE_MODE_DIGEST, 0) != TEE_SUCCESS)
        return 0;
    if (TEE_DigestDoFinal(op, len ? data : NULL, len, digest, &digest_len) != TEE_SUCCESS ||
        digest_len != sizeof(digest))
        goto free_op;
    TEE_FreeOperation(op);

    if (TEE_AllocateOperation(&op, TEE_ALG_RSASSA_PKCS1_V1_5_SHA256,
                              TEE_MODE_SIGN, RSA_BITS) != TEE_SUCCESS)
        goto clear_digest;
    if (TEE_SetOperationKey(op, signer) == TEE_SUCCESS &&
        TEE_AsymmetricSignDigest(op, NULL, 0, digest, digest_len,
                                 signature, &signature_len) == TEE_SUCCESS &&
        signature_len == RSA_BYTES)
        ok = 1;

free_op:
    TEE_FreeOperation(op);
clear_digest:
    TEE_MemFill(digest, 0, sizeof(digest));
    if (!ok)
        TEE_MemFill(signature, 0, RSA_BYTES);
    return ok;
}
