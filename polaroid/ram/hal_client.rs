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
    const MAX_SIZE: usize = 512;

    fn execute(&mut self, req: &[u8]) -> binder::Result<Vec<u8>> {
        let end = matches!(req, [0x82, 0x18, 0x1c, 0x80]);
        if !end && !matches!(req, [0x82, 0x11, 0x80] | [0x82, 0x18, 0x51, 0x80]) {
            return Err(failure());
        }
        let mut buf = [0u8; 64];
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
