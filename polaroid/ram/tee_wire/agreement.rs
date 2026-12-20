// Single-participant QEMU diagnostic. No provisioning or persistent key storage.
use super::{device, TEE_GenerateRandom};
use alloc::{boxed::Box, vec, vec::Vec};
use kmr_common::{
    crypto::{aes, hmac, AccumulatingOperation, AesCmac, Hmac, OpaqueOr},
    km_err, Error,
};
use kmr_wire::keymint::Digest;

extern "C" {
    fn agreement_clear(data: *mut u8, length: usize);
    fn agreement_mac(
        output_len: u32,
        key: *const u8,
        data: *const u8,
        length: usize,
        output: *mut u8,
    ) -> i32;
}

// Shared across sessions only when the boot-scoped TA owns the KeyMint instance.
pub struct BootKey {
    kak: aes::Key,
    root: hmac::Key,
}

impl BootKey {
    pub fn new() -> Box<Self> {
        let mut key = Box::new(Self {
            kak: aes::Key::Aes256([0; 32]),
            root: hmac::Key::new(vec![0; 32]),
        });
        if let aes::Key::Aes256(bytes) = &mut key.kak {
            // SAFETY: OP-TEE fills the entire live array or terminates the TA.
            unsafe { TEE_GenerateRandom(bytes.as_mut_ptr(), bytes.len()) }
        }
        // Independent root material for AOSP keyblob HKDF. Fill in place so
        // there is no intermediate root key on the stack.
        let root = &mut key.root.0;
        // SAFETY: OP-TEE fills the entire live buffer or terminates the TA.
        unsafe { TEE_GenerateRandom(root.as_mut_ptr(), root.len()) }
        key
    }
}

impl device::RetrieveKeyMaterial for BootKey {
    fn root_kek(&self, context: &[u8]) -> Result<OpaqueOr<hmac::Key>, Error> {
        // RetrieveKeyMaterial::kek_context() uses the empty context.
        if !context.is_empty() {
            return Err(km_err!(InvalidKeyBlob, "unexpected KEK context"));
        }
        Ok(hmac::Key::new_from(&self.root.0)?.into())
    }

    fn kak(&self) -> Result<OpaqueOr<aes::Key>, Error> {
        Ok(self.kak.clone().into())
    }
}

pub struct Provider;

// Retain AOSP key types with ZeroizeOnDrop. AOSP implements CKDF over
// AesCmac and HKDF over Hmac. AES-256 keyblob expansion authenticates the
// derivation input, serialized characteristics and hidden parameters, then
// a counter byte. Bound this separately from the agreement CMAC transcript.
const CMAC_LIMIT: usize = 256;
const HMAC_LIMIT: usize = 1024;

enum Key {
    Cmac(aes::Key),
    Hmac(hmac::Key),
}

struct Operation {
    key: Key,
    input: Vec<u8>,
}

impl Drop for Operation {
    fn drop(&mut self) {
        // HKDF extract passes the root material as the message. Wipe it on
        // both finish and cancellation. The buffer never grows past its
        // initial reservation, so no earlier copies are freed by reallocation.
        if !self.input.is_empty() {
            // SAFETY: the initialized prefix is writable until Drop returns.
            unsafe { agreement_clear(self.input.as_mut_ptr(), self.input.len()) }
        }
    }
}

impl AesCmac for Provider {
    fn begin(&self, key: OpaqueOr<aes::Key>) -> Result<Box<dyn AccumulatingOperation>, Error> {
        let OpaqueOr::Explicit(key @ aes::Key::Aes256(_)) = key else {
            return Err(km_err!(UnsupportedKeySize, "expected AES-256"));
        };
        Ok(Box::new(Operation {
            key: Key::Cmac(key),
            input: kmr_common::vec_try_with_capacity!(CMAC_LIMIT)?,
        }))
    }
}

impl Hmac for Provider {
    fn begin(
        &self,
        key: OpaqueOr<hmac::Key>,
        digest: Digest,
    ) -> Result<Box<dyn AccumulatingOperation>, Error> {
        let OpaqueOr::Explicit(key) = key else {
            return Err(km_err!(Unimplemented, "opaque HMAC key"));
        };
        if digest != Digest::Sha256 || key.0.len() != 32 {
            return Err(km_err!(
                InvalidArgument,
                "expected HMAC-SHA256 with a 256-bit key"
            ));
        }
        Ok(Box::new(Operation {
            key: Key::Hmac(key),
            input: kmr_common::vec_try_with_capacity!(HMAC_LIMIT)?,
        }))
    }
}

impl AccumulatingOperation for Operation {
    fn update(&mut self, data: &[u8]) -> Result<(), Error> {
        let limit = match &self.key {
            Key::Cmac(_) => CMAC_LIMIT,
            Key::Hmac(_) => HMAC_LIMIT,
        };
        if data.len() > limit - self.input.len() {
            return Err(km_err!(InvalidInputLength, "MAC input too long"));
        }
        self.input.extend_from_slice(data);
        Ok(())
    }

    fn finish(self: Box<Self>) -> Result<Vec<u8>, Error> {
        let (key, size) = match &self.key {
            Key::Cmac(aes::Key::Aes256(bytes)) => (bytes.as_ptr(), 16),
            Key::Hmac(key) => (key.0.as_ptr(), 32),
            _ => return Err(km_err!(InvalidArgument, "unexpected agreement key")),
        };
        let mut out = vec![0; size];
        // SAFETY: both key variants hold 32 bytes. All buffers remain live
        // through the synchronous OP-TEE operation.
        let ok = unsafe {
            agreement_mac(
                size as u32,
                key,
                self.input.as_ptr(),
                self.input.len(),
                out.as_mut_ptr(),
            )
        };
        if ok != 1 {
            return Err(km_err!(UnknownError, "OP-TEE MAC failed"));
        }
        Ok(out)
    }
}
