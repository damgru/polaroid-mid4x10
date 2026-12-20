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
use alloc::boxed::Box;
use kmr_common::crypto;
use kmr_ta::{device, HardwareInfo, KeyMintTa, RpcInfo, RpcInfoV3};
use kmr_wire::keymint::SecurityLevel;

// This diagnostic must never service key operations. Fail closed if a new
// code path starts depending on an unavailable provider.
struct Unavailable;
impl crypto::Rng for Unavailable {
    fn add_entropy(&mut self, _: &[u8]) {
        panic!()
    }
    fn fill_bytes(&mut self, _: &mut [u8]) {
        panic!()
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
        rng: Box::new(Unavailable),
        clock: None,
        compare: Box::new(Unavailable),
        aes: Box::new(crypto::NoOpAes),
        des: Box::new(crypto::NoOpDes),
        hmac: Box::new(crypto::NoOpHmac),
        rsa: Box::new(crypto::NoOpRsa),
        ec: Box::new(crypto::NoOpEc),
        ckdf: Box::new(crypto::NoOpAesCmac),
        hkdf: Box::new(crypto::NoOpHmac),
        sha256: Box::new(Unavailable),
        mldsa: Box::new(crypto::NoOpMlDsa),
    };
    let dev = device::Implementation {
        keys: Box::new(device::NoOpRetrieveKeyMaterial),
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

// The C entry point owns a 3-byte input copy and a 64-byte output buffer.
#[no_mangle]
pub unsafe extern "C" fn hardware_info(input: *const u8, output: *mut u8) -> usize {
    let request = core::slice::from_raw_parts(input, 3);
    if request != [0x82, 0x11, 0x80] {
        return 0;
    }
    let data = diagnostic_ta().process(request);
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
