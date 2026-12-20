// QEMU diagnostic only. This TA does not provide any KeyMint services.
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
use alloc::boxed::Box;
use kmr_common::crypto;
use kmr_ta::{device, HardwareInfo, KeyMintTa, RpcInfo, RpcInfoV3};
use kmr_wire::keymint::SecurityLevel;

// This diagnostic must never service key operations. Fail closed if a new
// code path starts depending on an unavailable provider.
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
impl crypto::ConstTimeEq for Unavailable {
    fn eq(&self, _: &[u8], _: &[u8]) -> bool {
        panic!()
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
        compare: Box::new(Unavailable),
        aes: Box::new(crypto::NoOpAes),
        des: Box::new(crypto::NoOpDes),
        hmac: Box::new(agreement::Provider),
        rsa: Box::new(crypto::NoOpRsa),
        ec: Box::new(crypto::NoOpEc),
        ckdf: Box::new(agreement::Provider),
        hkdf: Box::new(crypto::NoOpHmac),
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
