// Single-participant QEMU diagnostic. No provisioning or persistent key storage.
use super::{device, TEE_GenerateRandom};
use alloc::{boxed::Box, vec, vec::Vec};
use kmr_common::{
    crypto::{aes, hmac, AccumulatingOperation, AesCmac, Hmac, OpaqueOr},
    km_err, Error,
};
use kmr_wire::keymint::Digest;

extern "C" {
    fn agreement_mac(
        output_len: u32,
        key: *const u8,
        data: *const u8,
        length: usize,
        output: *mut u8,
    ) -> i32;
}

pub struct BootKey(aes::Key);

impl BootKey {
    pub fn new() -> Box<Self> {
        let mut key = Box::new(Self(aes::Key::Aes256([0; 32])));
        if let aes::Key::Aes256(bytes) = &mut key.0 {
            // SAFETY: OP-TEE fills the entire live array or terminates the TA.
            unsafe { TEE_GenerateRandom(bytes.as_mut_ptr(), bytes.len()) }
        }
        key
    }
}

impl device::RetrieveKeyMaterial for BootKey {
    fn root_kek(&self, _: &[u8]) -> Result<OpaqueOr<hmac::Key>, Error> {
        Err(km_err!(Unimplemented, "no key storage"))
    }

    fn kak(&self) -> Result<OpaqueOr<aes::Key>, Error> {
        Ok(self.0.clone().into())
    }
}

pub struct Provider;

// Retain AOSP key types with ZeroizeOnDrop. AOSP implements CKDF over
// AesCmac and constructs the agreement transcript and verification data.
enum Key {
    Cmac(aes::Key),
    Hmac(hmac::Key),
}

struct Operation {
    key: Key,
    input: Vec<u8>,
}

impl AesCmac for Provider {
    fn begin(&self, key: OpaqueOr<aes::Key>) -> Result<Box<dyn AccumulatingOperation>, Error> {
        let OpaqueOr::Explicit(key @ aes::Key::Aes256(_)) = key else {
            return Err(km_err!(UnsupportedKeySize, "expected AES-256"));
        };
        Ok(Box::new(Operation {
            key: Key::Cmac(key),
            input: Vec::new(),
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
            return Err(km_err!(InvalidArgument, "expected agreement HMAC"));
        }
        Ok(Box::new(Operation {
            key: Key::Hmac(key),
            input: Vec::new(),
        }))
    }
}

impl AccumulatingOperation for Operation {
    fn update(&mut self, data: &[u8]) -> Result<(), Error> {
        if data.len() > 256 - self.input.len() {
            return Err(km_err!(InvalidInputLength, "agreement input too long"));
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
