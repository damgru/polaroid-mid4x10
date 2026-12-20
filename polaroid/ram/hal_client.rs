//! Diskless QEMU exercise of the AOSP AIDL HAL client, without registering a service.
use kmr_hal::{
    binder, extract_rsp,
    hal::keymint::{IKeyMintDevice::IKeyMintDevice, SecurityLevel::SecurityLevel},
    hal::sharedsecret::ISharedSecret::ISharedSecret,
    keymint, sharedsecret, SerializedChannel,
};
use std::sync::{Arc, Mutex};

extern "C" {
    fn hal_exchange(fd: i32, input: *const u8, len: usize, output: *mut u8, cap: usize) -> i32;
}

#[derive(Debug)]
struct Channel(i32);

fn failure() -> binder::Status {
    binder::Status::new_exception(binder::ExceptionCode::ILLEGAL_STATE, None)
}

impl SerializedChannel for Channel {
    const MAX_SIZE: usize = 64;

    fn execute(&mut self, req: &[u8]) -> binder::Result<Vec<u8>> {
        // Only the two read-only requests accepted by this diagnostic TA.
        if !matches!(req, [0x82, 0x11, 0x80] | [0x82, 0x18, 0x51, 0x80]) {
            return Err(failure());
        }
        let mut buf = [0u8; Self::MAX_SIZE];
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
        Ok(rsp.to_vec())
    }
}

fn check(fd: i32) -> binder::Result<bool> {
    let channel = Arc::new(Mutex::new(Channel(fd)));
    let info = keymint::Device::new(channel.clone()).getHardwareInfo()?;
    if info.versionNumber != 0
        || info.securityLevel != SecurityLevel::SOFTWARE
        || info.keyMintName != "QEMU probe"
        || info.keyMintAuthorName != "mid4x10"
        || !info.timestampTokenRequired
    {
        return Ok(false);
    }
    let shared = sharedsecret::Device::new(channel);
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
