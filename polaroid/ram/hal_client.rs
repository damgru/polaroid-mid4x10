//! Diskless QEMU exercise of the AOSP AIDL HAL client, local or via Binder IPC.
use binder::{
    binder_impl::IBinderInternal,
    unstable_api::{new_spibinder, AIBinder, AsNative},
    FromIBinder,
};
use kmr_hal::{
    binder, extract_rsp,
    hal::keymint::{IKeyMintDevice::IKeyMintDevice, SecurityLevel::SecurityLevel},
    hal::sharedsecret::ISharedSecret::ISharedSecret,
    keymint, sharedsecret, SerializedChannel,
};
use std::sync::{Arc, Mutex};

extern "C" {
    fn verify_ended(fd: i32, expected: i32) -> i32;
    fn publish_hal(keymint: *mut AIBinder, shared: *mut AIBinder, ready: i32) -> i32;
    fn hal_exchange(fd: i32, input: *const u8, len: usize, output: *mut u8, cap: usize) -> i32;
}

#[derive(Debug)]
struct Channel(i32);

fn failure() -> binder::Status {
    binder::Status::new_exception(binder::ExceptionCode::ILLEGAL_STATE, None)
}

impl SerializedChannel for Channel {
    // The generated HAL also instantiates operations with 350 bytes of overhead.
    const MAX_SIZE: usize = 1024;

    fn execute(&mut self, req: &[u8]) -> binder::Result<Vec<u8>> {
        let end = matches!(req, [0x82, 0x18, 0x1c, 0x80]);
        // A single KeyParam with Tag::ModuleHash (-1879047468) and a SHA-256 digest.
        let module_hash = req.len() == 45
            && req.starts_with(&[
                0x82, 0x18, 0x91, 0x81, 0x81, 0x82, 0x3a, 0x6f, 0xff, 0xfd, 0x2b, 0x58, 32,
            ]);
        let entropy = req.len() == 69 && req.starts_with(&[0x82, 0x12, 0x81, 0x58, 64]);
        let agreement = req.len() == 41
            && req.starts_with(&[0x82, 0x18, 0x52, 0x81, 0x81, 0x82, 0x40, 0x58, 32]);
        // The larger, boot-scoped command has its own bounds and a typed
        // allowlist in the TA. Keep the original probes on command 1.
        let key = req.len() <= Self::MAX_SIZE
            && matches!(
                req,
                [0x82, 0x13 | 0x14, ..] | [0x82, 0x18, 0x1a | 0x1e | 0x32..=0x34, ..]
            );
        if !key
            && !end
            && !entropy
            && !agreement
            && !module_hash
            && !matches!(req, [0x82, 0x11, 0x80] | [0x82, 0x18, 0x51, 0x80])
        {
            return Err(failure());
        }
        // Reserve space for the eleven-parameter odsign RSA profile before generation.
        let large = req.len() > 512 || req.starts_with(&[0x82, 0x13, 0x82, 0x8b]);
        let mut storage = [0u8; 2048];
        let buf = &mut storage[..if large {
            2048
        } else if key {
            1024
        } else {
            64
        }];
        // SAFETY: The synchronous C adapter borrows both slices for this call only.
        let len =
            unsafe { hal_exchange(self.0, req.as_ptr(), req.len(), buf.as_mut_ptr(), buf.len()) };
        if len < 2 || len as usize > buf.len() || buf[0] != 0 {
            return Err(failure());
        }
        let (more, rsp) = extract_rsp(&buf[..len as usize])?;
        if more {
            return Err(failure());
        }
        // SAFETY: the server still owns the descriptor. The previous OP-TEE
        // session was closed by hal_exchange. Verify state in a new one.
        if end && unsafe { verify_ended(self.0, 1) } != 1 {
            return Err(failure());
        }
        Ok(rsp.to_vec())
    }
}

fn check(fd: i32) -> binder::Result<bool> {
    let channel = Arc::new(Mutex::new(Channel(fd)));
    check_devices(
        &keymint::Device::new(channel.clone()),
        &sharedsecret::Device::new(channel),
    )
}

fn check_devices(km: &dyn IKeyMintDevice, shared: &dyn ISharedSecret) -> binder::Result<bool> {
    let info = km.getHardwareInfo()?;
    if info.versionNumber != 0
        || info.securityLevel != SecurityLevel::SOFTWARE
        || info.keyMintName != "QEMU probe"
        || info.keyMintAuthorName != "mid4x10"
        || !info.timestampTokenRequired
    {
        return Ok(false);
    }
    let first = shared.getSharedSecretParameters()?;
    let second = shared.getSharedSecretParameters()?;
    Ok(first.seed.is_empty()
        && second.seed.is_empty()
        && first.nonce.len() == 32
        && first.nonce.iter().any(|b| *b != 0)
        && first.nonce == second.nonce)
}

#[no_mangle]
pub extern "C" fn hal_check(fd: i32) -> i32 {
    i32::from(fd >= 0 && matches!(check(fd), Ok(true)))
}

#[no_mangle]
extern "C" fn hal_serve(fd: i32, ready: i32) -> i32 {
    let channel = Arc::new(Mutex::new(Channel(fd)));
    let mut km = keymint::Device::new_as_binder(channel.clone()).as_binder();
    let mut shared = sharedsecret::Device::new_as_binder(channel).as_binder();
    // SAFETY: Both strong references outlive the serving loop.
    unsafe { publish_hal(km.as_native_mut(), shared.as_native_mut(), ready) }
}

fn remote_check(mut context: binder::SpIBinder, early: bool) -> binder::Result<bool> {
    let mut km = context.get_extension()?.ok_or_else(failure)?;
    let shared = km.get_extension()?.ok_or_else(failure)?;
    validate_remote(km, shared, early)
}

fn validate_remote(
    km: binder::SpIBinder,
    shared: binder::SpIBinder,
    early: bool,
) -> binder::Result<bool> {
    if !km.is_remote() || !shared.is_remote() {
        return Ok(false);
    }
    let km = <dyn IKeyMintDevice as FromIBinder>::try_from(km)?;
    let shared = <dyn ISharedSecret as FromIBinder>::try_from(shared)?;
    if !check_devices(&*km, &*shared)? {
        return Ok(false);
    }
    if early {
        let before = shared.getSharedSecretParameters()?;
        km.earlyBootEnded()?;
        km.earlyBootEnded()?;
        let after = shared.getSharedSecretParameters()?;
        return Ok(before.nonce.len() == 32 && before.nonce == after.nonce);
    }
    Ok(true)
}

#[no_mangle]
extern "C" fn hal_remote(remote: *mut AIBinder, early: i32) -> i32 {
    // SAFETY: AIBinder_fromPlatformBinder transfers one strong reference.
    let Some(km) = (unsafe { new_spibinder(remote) }) else {
        return 0;
    };
    match remote_check(km, early != 0) {
        Ok(true) => 1,
        Ok(false) => -1,
        Err(_) => 0,
    }
}

// Only linked for a disposable guest with its own VINTF manifest.
#[cfg(registry)]
mod registry {
    use super::*;
    const KM: &str = "android.hardware.security.keymint.IKeyMintDevice/default";
    const SS: &str = "android.hardware.security.sharedsecret.ISharedSecret/default";

    #[no_mangle]
    pub extern "C" fn hal_register(fd: i32) -> i32 {
        // SAFETY: the dedicated server owns fd until exit.
        if fd < 0 || unsafe { verify_ended(fd, 0) } != 1 {
            return 41;
        }
        let channel = Arc::new(Mutex::new(Channel(fd)));
        let km = keymint::Device::new_as_binder(channel.clone());
        let shared = sharedsecret::Device::new_as_binder(channel);
        if binder::add_service(SS, shared.as_binder()).is_err() {
            return 42;
        }
        if binder::add_service(KM, km.as_binder()).is_err() {
            return 43;
        }
        binder::ProcessState::join_thread_pool();
        44
    }

    fn verify_modules(digest: &[u8]) -> binder::Result<bool> {
        use kmr_hal::hal::keymint::{
            KeyParameter::KeyParameter, KeyParameterValue::KeyParameterValue, Tag::Tag,
        };
        let km = binder::check_service(KM).ok_or_else(failure)?;
        if !km.is_remote() {
            return Ok(false);
        }
        let km = <dyn IKeyMintDevice as FromIBinder>::try_from(km)?;
        let send = |value| {
            km.setAdditionalAttestationInfo(&[KeyParameter {
                tag: Tag::MODULE_HASH,
                value: KeyParameterValue::Blob(value),
            }])
        };
        // keystore2 must already have delivered the active module hash.
        // Try a conflicting digest first so this test cannot initialize it.
        let mut other = digest.to_vec();
        other[0] ^= 1;
        if !matches!(send(other), Err(e) if e.service_specific_error() == -86) {
            return Ok(false);
        }
        send(digest.to_vec())?;
        Ok(true)
    }

    #[no_mangle]
    pub unsafe extern "C" fn hal_modules(expected: *const u8) -> i32 {
        // SAFETY: the launcher supplies a fixed 32-byte SHA-256 digest.
        let digest = unsafe { std::slice::from_raw_parts(expected, 32) };
        if matches!(verify_modules(digest), Ok(true)) {
            0
        } else {
            57
        }
    }

    fn agreement() -> binder::Result<bool> {
        let shared = binder::check_service(SS).ok_or_else(failure)?;
        if !shared.is_remote() {
            return Ok(false);
        }
        let shared = <dyn ISharedSecret as FromIBinder>::try_from(shared)?;
        let params = shared.getSharedSecretParameters()?;
        if !params.seed.is_empty() || params.nonce.len() != 32 {
            return Ok(false);
        }
        let mut other = params.clone();
        other.nonce[0] ^= 1;
        // Require KeyMint INVALID_ARGUMENT, not a transport failure.
        if !matches!(shared.computeSharedSecret(&[other]), Err(e) if e.service_specific_error() == -38)
        {
            return Ok(false);
        }
        let first = shared.computeSharedSecret(std::slice::from_ref(&params))?;
        let second = shared.computeSharedSecret(&[params])?;
        Ok(first.len() == 32 && first == second)
    }

    #[no_mangle]
    pub extern "C" fn hal_agreement() -> i32 {
        if matches!(agreement(), Ok(true)) {
            0
        } else {
            56
        }
    }

    // Public test vector: zero AES-256 key, 96-bit zero IV and 16 zero bytes.
    // The test runs only on a disposable VM, independently of LockSettings.
    fn protector() -> binder::Result<bool> {
        use kmr_hal::hal::keymint::{
            Algorithm::Algorithm, BlockMode::BlockMode, KeyFormat::KeyFormat,
            KeyParameter::KeyParameter, KeyParameterValue::KeyParameterValue as V,
            KeyPurpose::KeyPurpose, PaddingMode::PaddingMode, Tag::Tag,
        };
        let km = binder::check_service(KM).ok_or_else(failure)?;
        if !km.is_remote() {
            return Ok(false);
        }
        let km = <dyn IKeyMintDevice as FromIBinder>::try_from(km)?;
        let param = |tag, value| KeyParameter { tag, value };
        let mut import = vec![
            param(Tag::ALGORITHM, V::Algorithm(Algorithm::AES)),
            param(Tag::BLOCK_MODE, V::BlockMode(BlockMode::GCM)),
            param(Tag::PADDING, V::PaddingMode(PaddingMode::NONE)),
            param(Tag::PURPOSE, V::KeyPurpose(KeyPurpose::DECRYPT)),
            param(Tag::MIN_MAC_LENGTH, V::Integer(96)),
            param(Tag::NO_AUTH_REQUIRED, V::BoolValue(true)),
            param(Tag::CREATION_DATETIME, V::DateTime(1)),
            param(Tag::ROLLBACK_RESISTANCE, V::BoolValue(true)),
        ];
        let send = |p: &[KeyParameter]| km.importKey(p, KeyFormat::RAW, &[0; 32], None);
        if !matches!(send(&import), Err(e) if e.service_specific_error() == -67) {
            return Ok(false);
        }
        import.pop();
        let blob = send(&import)?.keyBlob;
        import.truncate(3);
        import.push(param(Tag::MAC_LENGTH, V::Integer(128)));
        import.push(param(Tag::NONCE, V::Blob(vec![0; 12])));
        let begin = || {
            km.begin(KeyPurpose::DECRYPT, &blob, &import, None)?
                .operation
                .ok_or_else(failure)
        };
        let text = [
            0xce, 0xa7, 0x40, 0x3d, 0x4d, 0x60, 0x6b, 0x6e, 0x07, 0x4e, 0xc5, 0xd3, 0xba, 0xf3,
            0x9d, 0x18, 0xd0, 0xd1, 0xc8, 0xa7, 0x99, 0x99, 0x6b, 0xf0, 0x26, 0x5b, 0x98, 0xb5,
            0xd4, 0x8a, 0xb9, 0x19,
        ];
        let op = begin()?;
        if !op.update(&text[..16], None, None)?.is_empty()
            || op.finish(Some(&text[16..]), None, None, None, None)? != [0; 16]
        {
            return Ok(false);
        }
        let mut bad = text;
        bad[31] ^= 1;
        Ok(
            matches!(begin()?.finish(Some(&bad), None, None, None, None),
                    Err(e) if e.service_specific_error() == -30),
        )
    }

    #[no_mangle]
    pub extern "C" fn hal_protector() -> i32 {
        if matches!(protector(), Ok(true)) {
            0
        } else {
            58
        }
    }

    // Android Wi-Fi KeystoreWrapper signs network identifiers. Only use
    // synthetic messages here and never print the MAC or keyblob.
    fn wifi_mac() -> binder::Result<bool> {
        use kmr_hal::hal::keymint::{
            Algorithm::Algorithm, Digest::Digest, KeyParameter::KeyParameter,
            KeyParameterValue::KeyParameterValue as V, KeyPurpose::KeyPurpose, Tag::Tag,
        };
        let km = binder::check_service(KM).ok_or_else(failure)?;
        if !km.is_remote() {
            return Ok(false);
        }
        let km = <dyn IKeyMintDevice as FromIBinder>::try_from(km)?;
        let param = |tag, value| KeyParameter { tag, value };
        let sign = [
            param(Tag::DIGEST, V::Digest(Digest::SHA_2_256)),
            param(Tag::MAC_LENGTH, V::Integer(256)),
        ];
        let generate = [
            param(Tag::KEY_SIZE, V::Integer(256)),
            param(Tag::ALGORITHM, V::Algorithm(Algorithm::HMAC)),
            param(Tag::PURPOSE, V::KeyPurpose(KeyPurpose::SIGN)),
            sign[0].clone(),
            param(Tag::MIN_MAC_LENGTH, V::Integer(256)),
            param(Tag::NO_AUTH_REQUIRED, V::BoolValue(true)),
            param(Tag::CREATION_DATETIME, V::DateTime(1)),
        ];
        let blob = km.generateKey(&generate, None)?.keyBlob;
        let mac = |input: &[u8]| {
            km.begin(KeyPurpose::SIGN, &blob, &sign, None)?
                .operation
                .ok_or_else(failure)?
                .finish(Some(input), None, None, None, None)
        };
        let first = mac(b"example-a")?;
        Ok(first.len() == 32 && first == mac(b"example-a")? && first != mac(b"example-b")?)
    }

    #[no_mangle]
    pub extern "C" fn hal_wifi_mac() -> i32 {
        if matches!(wifi_mac(), Ok(true)) {
            0
        } else {
            59
        }
    }

    fn feed(data: &[u8]) -> binder::Result<bool> {
        let km = binder::check_service(KM).ok_or_else(failure)?;
        if !km.is_remote() {
            return Ok(false);
        }
        let km = <dyn IKeyMintDevice as FromIBinder>::try_from(km)?;
        // This guest accepts only the 64-byte contribution used by keystore2.
        if km.addRngEntropy(&data[..63]).is_ok() {
            return Ok(false);
        }
        km.addRngEntropy(data)?;
        Ok(km.getHardwareInfo()?.securityLevel == SecurityLevel::SOFTWARE)
    }

    #[no_mangle]
    pub unsafe extern "C" fn hal_entropy(data: *const u8) -> i32 {
        // SAFETY: the launcher owns a 64-byte buffer for this synchronous call.
        let bytes = unsafe { std::slice::from_raw_parts(data, 64) };
        if matches!(feed(bytes), Ok(true)) {
            0
        } else {
            55
        }
    }

    #[no_mangle]
    pub extern "C" fn hal_lookup() -> i32 {
        lookup(true)
    }

    // Only the product vdc/vold path may end early boot in this guest.
    #[no_mangle]
    pub extern "C" fn hal_discover() -> i32 {
        lookup(false)
    }

    fn lookup(early: bool) -> i32 {
        if binder::is_declared(KM) != Ok(true) || binder::is_declared(SS) != Ok(true) {
            return 51;
        }
        let Some(km) = binder::wait_for_service(KM) else {
            return 52;
        };
        let Some(shared) = binder::check_service(SS) else {
            return 53;
        };
        if !matches!(validate_remote(km, shared, early), Ok(true)) {
            return 54;
        }
        0
    }
}
