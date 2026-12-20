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
