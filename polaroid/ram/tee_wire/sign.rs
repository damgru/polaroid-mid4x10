// QEMU only. AOSP seals the opaque handle in the keyblob. The private key
// stays in the OP-TEE transient object owned by sign.c for this boot.
use alloc::{boxed::Box, vec::Vec};
use der::{asn1::UintRef, Encode};
use kmr_common::{
    crypto::{self, rsa, AccumulatingOperation, KeyMaterial, OpaqueKeyMaterial, OpaqueOr},
    km_err, vec_try, vec_try_with_capacity, Error,
};
use kmr_wire::{
    keymint::{Digest, KeyParam, KeyPurpose, PaddingMode},
    KeySizeInBits, RsaExponent,
};

const ID_LEN: usize = 32;
const RSA_BYTES: usize = 256;
const MAX_INPUT: usize = 4096;
const EXPONENT: RsaExponent = RsaExponent(65537);

extern "C" {
    fn signer_create(id: *mut u8, modulus: *mut u8) -> i32;
    fn signer_sign(id: *const u8, data: *const u8, len: usize, signature: *mut u8) -> i32;
    fn agreement_clear(data: *mut u8, length: usize);
}

pub struct Provider;

fn handle(key: &OpaqueOr<rsa::Key>) -> Result<&[u8], Error> {
    match key {
        OpaqueOr::Opaque(OpaqueKeyMaterial(bytes))
            if bytes.len() == ID_LEN + RSA_BYTES && bytes[ID_LEN] & 0x80 != 0 =>
        {
            Ok(bytes)
        }
        _ => Err(km_err!(InvalidKeyBlob, "expected opaque RSA-2048 handle")),
    }
}

impl crypto::Rsa for Provider {
    fn generate_key(
        &self,
        _: &mut dyn crypto::Rng,
        size: KeySizeInBits,
        exponent: RsaExponent,
        params: &[KeyParam],
    ) -> Result<KeyMaterial, Error> {
        if size != KeySizeInBits(2048) {
            return Err(km_err!(UnsupportedKeySize, "expected RSA-2048"));
        }
        if exponent != EXPONENT {
            return Err(km_err!(InvalidArgument, "expected RSA exponent 65537"));
        }
        // KeyMint validates the general authorizations. Only advertise the
        // specific signing profile implemented by this diagnostic.
        if !params.contains(&KeyParam::Purpose(KeyPurpose::Sign))
            || !params.contains(&KeyParam::Digest(Digest::Sha256))
            || !params.contains(&KeyParam::Padding(PaddingMode::RsaPkcs115Sign))
            || params.iter().any(|p| match p {
                KeyParam::Purpose(v) => *v != KeyPurpose::Sign,
                KeyParam::Digest(v) => *v != Digest::Sha256,
                KeyParam::Padding(v) => *v != PaddingMode::RsaPkcs115Sign,
                _ => false,
            })
        {
            return Err(km_err!(
                InvalidArgument,
                "expected PKCS1 SHA256 signing only"
            ));
        }

        let mut bytes = vec_try![0; ID_LEN + RSA_BYTES]?;
        let (id, modulus) = bytes.split_at_mut(ID_LEN);
        // SAFETY: disjoint writable 32-byte and 256-byte slices. Both are
        // valid for the duration of this synchronous TA call.
        if unsafe { signer_create(id.as_mut_ptr(), modulus.as_mut_ptr()) } != 1 {
            return Err(km_err!(UnknownError, "OP-TEE RSA generation failed"));
        }
        Ok(KeyMaterial::Rsa(OpaqueKeyMaterial(bytes).into()))
    }

    fn import_pkcs8_key(
        &self,
        _: &[u8],
        _: &[KeyParam],
    ) -> Result<(KeyMaterial, KeySizeInBits, RsaExponent), Error> {
        Err(km_err!(UnsupportedKeyFormat, "RSA import unavailable"))
    }

    fn subject_public_key(&self, key: &OpaqueOr<rsa::Key>) -> Result<Vec<u8>, Error> {
        // AOSP wraps the PKCS#1 DER sequence in SubjectPublicKeyInfo.
        let modulus = &handle(key)?[ID_LEN..];
        let exponent = EXPONENT.0.to_be_bytes();
        pkcs1::RsaPublicKey {
            modulus: UintRef::new(modulus)
                .map_err(|_| km_err!(InvalidKeyBlob, "invalid RSA modulus"))?,
            public_exponent: UintRef::new(&exponent)
                .map_err(|_| km_err!(UnknownError, "invalid RSA exponent"))?,
        }
        .to_der()
        .map_err(|_| km_err!(UnknownError, "RSA public key encoding failed"))
    }

    fn begin_decrypt(
        &self,
        _: OpaqueOr<rsa::Key>,
        _: rsa::DecryptionMode,
    ) -> Result<Box<dyn AccumulatingOperation>, Error> {
        Err(km_err!(UnsupportedPurpose, "RSA decryption unavailable"))
    }

    fn begin_sign(
        &self,
        key: OpaqueOr<rsa::Key>,
        mode: rsa::SignMode,
    ) -> Result<Box<dyn AccumulatingOperation>, Error> {
        match mode {
            rsa::SignMode::Pkcs1_1_5Padding(Digest::Sha256) => (),
            rsa::SignMode::Pkcs1_1_5Padding(_) => {
                return Err(km_err!(UnsupportedDigest, "expected SHA256"))
            }
            _ => return Err(km_err!(UnsupportedPaddingMode, "expected PKCS1 v1.5")),
        }
        let bytes = handle(&key)?;
        let mut op = Box::new(Operation {
            id: [0; ID_LEN],
            input: vec_try_with_capacity!(MAX_INPUT)?,
        });
        op.id.copy_from_slice(&bytes[..ID_LEN]);
        Ok(op)
    }
}

struct Operation {
    id: [u8; ID_LEN],
    input: Vec<u8>,
}

impl AccumulatingOperation for Operation {
    fn update(&mut self, data: &[u8]) -> Result<(), Error> {
        if data.len() > MAX_INPUT - self.input.len() {
            return Err(km_err!(InvalidInputLength, "RSA input too long"));
        }
        self.input.extend_from_slice(data);
        Ok(())
    }

    fn finish(self: Box<Self>) -> Result<Vec<u8>, Error> {
        let mut signature = vec_try![0; RSA_BYTES]?;
        // SAFETY: sign.c checks the active 32-byte handle and signs the
        // bounded message synchronously into a 256-byte destination.
        let ok = unsafe {
            signer_sign(
                self.id.as_ptr(),
                self.input.as_ptr(),
                self.input.len(),
                signature.as_mut_ptr(),
            )
        };
        if ok != 1 {
            return Err(km_err!(UnknownError, "OP-TEE RSA signing failed"));
        }
        Ok(signature)
    }
}

impl Drop for Operation {
    fn drop(&mut self) {
        // SAFETY: both buffers remain writable here. Preallocation avoids
        // reallocation of message fragments before completion or abort.
        unsafe {
            agreement_clear(self.id.as_mut_ptr(), self.id.len());
            if !self.input.is_empty() {
                agreement_clear(self.input.as_mut_ptr(), self.input.len());
            }
        }
    }
}
