// QEMU diagnostic only. Software level only, no persistent key storage.
#![no_std]

use core::alloc::{GlobalAlloc, Layout};
use kmr_wire::{
    keymint::ErrorCode,
    types::{PerformOpReq, PerformOpResponse},
    AsCborValue,
};

extern "C" {
    fn memalign(align: usize, size: usize) -> *mut u8;
    fn free(ptr: *mut u8);
    fn TEE_GenerateRandom(dest: *mut u8, len: usize);
    fn feed_entropy(bytes: *const u8, len: usize);
    fn TEE_MemCompare(a: *const u8, b: *const u8, len: usize) -> i32;
    fn TEE_Panic(code: u32) -> !;
}

struct Alloc;
#[global_allocator]
static HEAP: Alloc = Alloc;

unsafe impl GlobalAlloc for Alloc {
    unsafe fn alloc(&self, layout: Layout) -> *mut u8 {
        memalign(layout.align().max(8), layout.size())
    }

    unsafe fn dealloc(&self, ptr: *mut u8, _: Layout) {
        free(ptr)
    }
}

#[panic_handler]
fn panic(_: &core::panic::PanicInfo) -> ! {
    unsafe { TEE_Panic(1) }
}

// Called with private, disjoint stack buffers, never direct pointers to shared memory.
#[no_mangle]
pub unsafe extern "C" fn wire_probe(input: *const u8, output: *mut u8) -> usize {
    let request = core::slice::from_raw_parts(input, 3);
    if !matches!(
        PerformOpReq::from_slice(request),
        Ok(PerformOpReq::DeviceGetHardwareInfo(_))
    ) {
        return 0;
    }
    let response = PerformOpResponse {
        error_code: ErrorCode::HardwareTypeUnavailable as i32,
        rsp: None,
    };
    let Ok(data) = response.into_vec() else {
        return 0;
    };
    let Ok(frames) = kmr_ta::split_rsp(&data, 5) else {
        return 0;
    };
    match frames.as_slice() {
        [frame] if frame.len() == 5 => {
            core::ptr::copy_nonoverlapping(frame.as_ptr(), output, frame.len());
            frame.len()
        }
        _ => 0,
    }
}

extern crate alloc;
mod agreement;
mod seal;
mod sign;
use alloc::boxed::Box;
use kmr_common::crypto;
use kmr_ta::{device, HardwareInfo, KeyMintTa, RpcInfo, RpcInfoV3};
use kmr_wire::keymint::SecurityLevel;

// No attestation or verified boot in this VM.
struct Unavailable;
struct TeeRandom;
impl crypto::Rng for TeeRandom {
    fn add_entropy(&mut self, data: &[u8]) {
        // SAFETY: the PTA consumes the borrowed input synchronously. The
        // entry point checks its result because Rng has no error return.
        unsafe { feed_entropy(data.as_ptr(), data.len()) }
    }
    fn fill_bytes(&mut self, dest: &mut [u8]) {
        unsafe { TEE_GenerateRandom(dest.as_mut_ptr(), dest.len()) }
    }
}
struct TeeCompare;
impl crypto::ConstTimeEq for TeeCompare {
    fn eq(&self, a: &[u8], b: &[u8]) -> bool {
        // OP-TEE 4.9 TEE_MemCompare uses consttime_memcmp.
        a.len() == b.len()
            && (a.is_empty() || unsafe { TEE_MemCompare(a.as_ptr(), b.as_ptr(), a.len()) == 0 })
    }
}
impl crypto::Sha256 for Unavailable {
    fn hash(&self, _: &[u8]) -> Result<[u8; 32], kmr_common::Error> {
        Err(kmr_common::km_err!(Unimplemented, "diagnostic only"))
    }
}

fn diagnostic_ta() -> KeyMintTa {
    let hw = HardwareInfo {
        security_level: SecurityLevel::Software,
        version_number: 0,
        impl_name: "QEMU probe",
        author_name: "mid4x10",
        unique_id: "diagnostic",
    };
    let rpc = RpcInfo::V3(RpcInfoV3 {
        author_name: hw.author_name,
        unique_id: hw.unique_id,
        fused: false,
        supported_num_of_keys_in_csr: 0,
    });
    let imp = crypto::Implementation {
        rng: Box::new(TeeRandom),
        clock: None,
        compare: Box::new(TeeCompare),
        aes: Box::new(seal::Provider),
        des: Box::new(crypto::NoOpDes),
        hmac: Box::new(agreement::Provider),
        rsa: Box::new(sign::Provider),
        ec: Box::new(crypto::NoOpEc),
        ckdf: Box::new(agreement::Provider),
        hkdf: Box::new(agreement::Provider),
        sha256: Box::new(Unavailable),
        mldsa: Box::new(crypto::NoOpMlDsa),
    };
    let dev = device::Implementation {
        keys: agreement::BootKey::new(),
        sign_info: None,
        attest_ids: None,
        sdd_mgr: None,
        bootloader: Box::new(device::BootloaderDone),
        sk_wrapper: None,
        tup: Box::new(device::TrustedPresenceUnsupported),
        legacy_key: None,
        rpc: Box::new(device::NoOpRetrieveRpcArtifacts),
    };
    KeyMintTa::new(hw, rpc, imp, dev)
}

// OP-TEE owns this opaque handle for the configured instance or session lifetime.
#[no_mangle]
pub extern "C" fn session_new() -> *mut KeyMintTa {
    Box::into_raw(Box::new(diagnostic_ta()))
}

#[no_mangle]
pub unsafe extern "C" fn session_drop(ctx: *mut KeyMintTa) {
    if !ctx.is_null() {
        drop(Box::from_raw(ctx));
    }
}

// The C entry point owns a bounded input copy and a 64-byte output buffer.
#[no_mangle]
pub unsafe extern "C" fn dispatch(
    ctx: *mut KeyMintTa,
    input: *const u8,
    len: usize,
    output: *mut u8,
) -> usize {
    let request = core::slice::from_raw_parts(input, len);
    // AOSP keystore2 feeds exactly 64 bytes. Accept only its canonical
    // encoding and one participant with an empty seed and 32-byte nonce.
    // A single KeyParam with Tag::ModuleHash (-1879047468) and a SHA-256 digest.
    let module_hash = request.len() == 45
        && request.starts_with(&[
            0x82, 0x18, 0x91, 0x81, 0x81, 0x82, 0x3a, 0x6f, 0xff, 0xfd, 0x2b, 0x58, 32,
        ]);
    let entropy = len == 69 && request.starts_with(&[0x82, 0x12, 0x81, 0x58, 64]);
    let agreement =
        len == 41 && request.starts_with(&[0x82, 0x18, 0x52, 0x81, 0x81, 0x82, 0x40, 0x58, 32]);
    if ctx.is_null()
        || !entropy
            && !agreement
            && !module_hash
            && !matches!(
                request,
                [0x82, 0x11, 0x80] | [0x82, 0x18, 0x51 | 0x1c, 0x80]
            )
    {
        return 0;
    }
    let data = (*ctx).process(request);
    let Ok(frames) = kmr_ta::split_rsp(&data, 64) else {
        return 0;
    };
    match frames.as_slice() {
        [frame] if frame.len() <= 64 => {
            core::ptr::copy_nonoverlapping(frame.as_ptr(), output, frame.len());
            frame.len()
        }
        _ => 0,
    }
}

// Called before and after earlyBootEnded in the boot-scoped QEMU test. The
// fixed, unverified input never comes from Android. The first call installs this
// synthetic value. The same call must fail after the transition.
#[no_mangle]
pub unsafe extern "C" fn check_ended(ctx: *mut KeyMintTa) -> i32 {
    use kmr_common::ErrorKind;
    use kmr_wire::keymint::{BootInfo, VerifiedBootState};
    let Some(ta) = ctx.as_mut() else { return -1 };
    let attempt = ta.set_boot_info(BootInfo {
        verified_boot_key: Default::default(),
        device_boot_locked: false,
        verified_boot_state: VerifiedBootState::Unverified,
        verified_boot_hash: Default::default(),
        boot_patchlevel: 0,
    });
    match attempt {
        Ok(()) => 0,
        Err(err) if matches!(err.kind(), ErrorKind::Hal(ErrorCode::EarlyBootEnded, _)) => 1,
        _ => -1,
    }
}

// Additional command for the disposable boot-scoped TA. Restrict generation
// to boot and Wi-Fi HMAC profiles and the odsign RSA certificate. AOSP validates the
// actual authorizations and enforces the early boot transition.
fn boot_key(request: &[u8], large: bool) -> bool {
    use kmr_wire::{
        keymint::{
            Algorithm, BlockMode, Digest, KeyFormat, KeyParam as P, KeyPurpose, PaddingMode,
        },
        KeySizeInBits, RsaExponent,
    };
    match PerformOpReq::from_slice(request) {
        Ok(PerformOpReq::DeviceGenerateKey(r)) => {
            let p = r.key_params;
            if large {
                return r.attestation_key.is_none()
                    && p.len() == 11
                    && p.contains(&P::Algorithm(Algorithm::Rsa))
                    && p.contains(&P::KeySize(KeySizeInBits(2048)))
                    && p.contains(&P::RsaPublicExponent(RsaExponent(65537)))
                    && p.contains(&P::Digest(Digest::Sha256))
                    && p.contains(&P::Padding(PaddingMode::RsaPkcs115Sign))
                    && p.contains(&P::Purpose(KeyPurpose::Sign))
                    && p.contains(&P::NoAuthRequired)
                    && p.contains(&P::MaxBootLevel(30))
                    && p.iter().any(|v| matches!(v, P::CreationDatetime(_)))
                    && p.iter().any(|v| matches!(v, P::CertificateNotBefore(_)))
                    && p.iter().any(|v| matches!(v, P::CertificateNotAfter(_)));
            }
            r.attestation_key.is_none()
                && p.contains(&P::Algorithm(Algorithm::Hmac))
                && p.contains(&P::KeySize(KeySizeInBits(256)))
                && p.contains(&P::MinMacLength(256))
                && p.contains(&P::Digest(Digest::Sha256))
                && p.contains(&P::Purpose(KeyPurpose::Sign))
                && p.contains(&P::NoAuthRequired)
                && ((p.len() == 7 && p.contains(&P::EarlyBootOnly))
                    // Android Wi-Fi KeystoreWrapper requests a signing-only
                    // HMAC with neither EarlyBootOnly nor MaxBootLevel.
                    || (p.len() == 7 && p.iter().any(|v| matches!(v, P::CreationDatetime(_))))
                    || (p.len() == 9
                        && p.contains(&P::Purpose(KeyPurpose::Verify))
                        && p.contains(&P::MaxBootLevel(30))
                        && p.iter().any(|v| matches!(v, P::CreationDatetime(_)))))
        }
        // Fresh user without a credential. Preserve the rollback request so
        // AOSP can report unavailable secure deletion and Android can decide
        // whether to retry. Never remove an authorization in the transport.
        Ok(PerformOpReq::DeviceImportKey(r)) => {
            let key = kmr_common::crypto::RawKeyMaterial(r.key_data);
            let p = r.key_params;
            !large
                && r.attestation_key.is_none()
                && r.key_format == KeyFormat::Raw
                && key.0.len() == 32
                && p.len() == 7 + usize::from(p.contains(&P::RollbackResistance))
                && p.contains(&P::Algorithm(Algorithm::Aes))
                && p.contains(&P::Purpose(KeyPurpose::Decrypt))
                && p.contains(&P::BlockMode(BlockMode::Gcm))
                && p.contains(&P::Padding(PaddingMode::None))
                && p.contains(&P::MinMacLength(96))
                && p.contains(&P::NoAuthRequired)
                && p.iter().any(|v| matches!(v, P::CreationDatetime(_)))
        }
        Ok(PerformOpReq::DeviceBegin(r)) if r.purpose == KeyPurpose::Decrypt => {
            let p = r.params;
            r.auth_token.is_none()
                && p.len() == 5
                && p.contains(&P::Algorithm(Algorithm::Aes))
                && p.contains(&P::BlockMode(BlockMode::Gcm))
                && p.contains(&P::Padding(PaddingMode::None))
                && p.contains(&P::MacLength(128))
                && p.iter().any(|v| matches!(v, P::Nonce(n) if n.len() == 12))
        }
        Ok(PerformOpReq::DeviceBegin(r)) => {
            matches!(r.purpose, KeyPurpose::Sign | KeyPurpose::Verify)
                && r.auth_token.is_none()
                && r.params.iter().all(|p| {
                    matches!(
                        p,
                        P::Digest(Digest::Sha256)
                            | P::MacLength(256)
                            | P::Algorithm(Algorithm::Hmac | Algorithm::Rsa)
                            | P::Padding(PaddingMode::RsaPkcs115Sign)
                    )
                })
        }
        Ok(PerformOpReq::DeviceGetKeyCharacteristics(r)) => {
            r.app_id.is_empty() && r.app_data.is_empty()
        }
        Ok(PerformOpReq::OperationUpdate(r)) => {
            r.auth_token.is_none() && r.timestamp_token.is_none()
        }
        Ok(PerformOpReq::OperationFinish(r)) => {
            r.auth_token.is_none() && r.timestamp_token.is_none() && r.confirmation_token.is_none()
        }
        Ok(PerformOpReq::OperationAbort(_)) => true,
        _ => false,
    }
}

// Caller supplies disjoint TA-owned buffers, never normal-world memory.
#[no_mangle]
pub unsafe extern "C" fn dispatch_key(
    ctx: *mut KeyMintTa,
    input: *const u8,
    len: usize,
    output: *mut u8,
    capacity: usize,
) -> usize {
    let request = core::slice::from_raw_parts(input, len);
    if ctx.is_null() || !matches!(capacity, 1024 | 2048) || !boot_key(request, capacity == 2048) {
        return 0;
    }
    let Ok(frames) = kmr_ta::split_rsp(&(*ctx).process(request), capacity) else {
        return 0;
    };
    match frames.as_slice() {
        [frame] if frame.len() <= capacity => {
            core::ptr::copy_nonoverlapping(frame.as_ptr(), output, frame.len());
            frame.len()
        }
        _ => 0,
    }
}
