// QEMU only. AOSP derives the per-blob AES-256 key and supplies the COSE
// nonce, authenticated data and a single record (common/src/keyblob.rs).
// LockSettings also imports a raw AES-256 key for GCM decryption without AAD.
use alloc::{boxed::Box, vec::Vec};
use kmr_common::{
    crypto::{self, aes, AadOperation, EmittingOperation, OpaqueOr, SymmetricOperation},
    km_err, try_to_vec, vec_try, Error,
};
use kmr_wire::{keymint::KeyParam, KeySizeInBits};

const TAG: usize = 16;
const MAX_RECORD: usize = 4096;

extern "C" {
    fn seal_gcm(
        decrypt: u32,
        key: *const u8,
        nonce: *const u8,
        aad: *const u8,
        aad_len: usize,
        input: *const u8,
        input_len: usize,
        output: *mut u8,
        output_len: usize,
    ) -> i32;
}

pub struct Provider;

impl crypto::Aes for Provider {
    // Import only. Do not enable client AES generation.
    fn generate_key(
        &self,
        _: &mut dyn crypto::Rng,
        _: aes::Variant,
        _: &[KeyParam],
    ) -> Result<crypto::KeyMaterial, Error> {
        Err(km_err!(
            UnsupportedAlgorithm,
            "client AES generation unavailable"
        ))
    }

    fn import_key(
        &self,
        data: &[u8],
        _: &[KeyParam],
    ) -> Result<(crypto::KeyMaterial, KeySizeInBits), Error> {
        // AOSP check_aes_import_params enforces RAW and matching KEY_SIZE.
        // Copy straight into the zeroizing AOSP key, without a temporary Vec.
        let key = aes::Key::Aes256(
            data.try_into()
                .map_err(|_| km_err!(UnsupportedKeySize, "expected 32-byte AES key"))?,
        );
        let size = key.size();
        Ok((crypto::KeyMaterial::Aes(key.into()), size))
    }

    fn begin(
        &self,
        _: OpaqueOr<aes::Key>,
        _: aes::CipherMode,
        _: SymmetricOperation,
    ) -> Result<Box<dyn EmittingOperation>, Error> {
        Err(km_err!(UnsupportedBlockMode, "AES-GCM only"))
    }

    fn begin_aead(
        &self,
        key: OpaqueOr<aes::Key>,
        mode: aes::GcmMode,
        dir: SymmetricOperation,
    ) -> Result<Box<dyn AadOperation>, Error> {
        let OpaqueOr::Explicit(key @ aes::Key::Aes256(_)) = key else {
            return Err(km_err!(UnsupportedKeySize, "expected AES-256 key"));
        };
        let aes::GcmMode::GcmTag16 { nonce } = mode else {
            return Err(km_err!(UnsupportedMacLength, "expected 128-bit tag"));
        };
        Ok(Box::new(Record {
            key,
            nonce,
            decrypt: matches!(dir, SymmetricOperation::Decrypt),
            state: State::Start,
        }))
    }
}

struct Record {
    key: aes::Key,
    nonce: [u8; aes::GCM_NONCE_SIZE],
    decrypt: bool,
    state: State,
}

enum State {
    Start,
    Aad(Vec<u8>),
    Ready(Vec<u8>, crypto::RawKeyMaterial),
    Failed,
}

impl AadOperation for Record {
    fn update_aad(&mut self, aad: &[u8]) -> Result<(), Error> {
        if !matches!(
            core::mem::replace(&mut self.state, State::Failed),
            State::Start
        ) || aad.is_empty()
            || aad.len() > MAX_RECORD
        {
            return Err(km_err!(InvalidArgument, "expected one keyblob AAD"));
        }
        self.state = State::Aad(try_to_vec(aad)?);
        Ok(())
    }
}

impl EmittingOperation for Record {
    fn update(&mut self, data: &[u8]) -> Result<Vec<u8>, Error> {
        let previous = core::mem::replace(&mut self.state, State::Failed);
        let aad = match previous {
            State::Aad(aad) => aad,
            State::Start if self.decrypt => {
                let mut input = Vec::new();
                input.try_reserve_exact(MAX_RECORD + TAG)?;
                return self.append_ciphertext(crypto::RawKeyMaterial(input), data);
            }
            State::Ready(aad, input) if self.decrypt && aad.is_empty() => {
                return self.append_ciphertext(input, data);
            }
            _ => return Err(km_err!(InvalidArgument, "unexpected GCM data")),
        };
        let tag = if self.decrypt { TAG } else { 0 };
        if data.len() <= tag || data.len() > MAX_RECORD + tag {
            return Err(km_err!(InvalidInputLength, "invalid keyblob record size"));
        }
        // RawKeyMaterial zeroizes the input on finish, abort or invalid update.
        self.state = State::Ready(aad, crypto::RawKeyMaterial(try_to_vec(data)?));
        Ok(Vec::new())
    }

    fn finish(self: Box<Self>) -> Result<Vec<u8>, Error> {
        let (aes::Key::Aes256(key), State::Ready(aad, input)) = (&self.key, &self.state) else {
            return Err(km_err!(InvalidArgument, "incomplete keyblob record"));
        };
        let len = if self.decrypt {
            if input.0.len() <= TAG {
                return Err(km_err!(InvalidInputLength, "missing GCM payload or tag"));
            }
            input.0.len() - TAG
        } else {
            input.0.len() + TAG
        };
        let mut out = crypto::RawKeyMaterial(vec_try![0u8; len]?);
        // SAFETY: key and nonce are fixed 32/12-byte arrays. All slices stay
        // live and disjoint until OP-TEE finishes, including tag verification.
        let ok = unsafe {
            seal_gcm(
                u32::from(self.decrypt),
                key.as_ptr(),
                self.nonce.as_ptr(),
                if aad.is_empty() {
                    core::ptr::null()
                } else {
                    aad.as_ptr()
                },
                aad.len(),
                input.0.as_ptr(),
                input.0.len(),
                out.0.as_mut_ptr(),
                out.0.len(),
            )
        };
        if ok != 1 {
            return Err(km_err!(VerificationFailed, "AES-GCM failed"));
        }
        Ok(core::mem::take(&mut out.0))
    }
}

impl Record {
    // Buffer split Android updates including the trailing tag. No plaintext
    // leaves this operation until OP-TEE has verified the entire message.
    fn append_ciphertext(
        &mut self,
        mut input: crypto::RawKeyMaterial,
        data: &[u8],
    ) -> Result<Vec<u8>, Error> {
        if data.len() > MAX_RECORD + TAG - input.0.len() {
            return Err(km_err!(InvalidInputLength, "GCM input too long"));
        }
        input.0.extend_from_slice(data);
        self.state = State::Ready(Vec::new(), input);
        Ok(Vec::new())
    }
}
