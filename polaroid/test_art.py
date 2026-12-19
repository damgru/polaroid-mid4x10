"""Require application OSR and correct Java output, not just VM startup."""
import unittest

from ram.art_smoke import verify, verify_sd


class ArtTest(unittest.TestCase):
    def test_sd_requires_one_successful_shell_service(self):
        log = (b"SVC_EXEC service 'art-test' pid 73 (uid 2000 gid 2000+0 context u:r:shell:s0) started; waiting...\n"
               b"Service 'art-test' (pid 73) exited with status 0 waiting took 7.889000 seconds\n")
        verify_sd(log)
        for malformed in (log + log, log.replace(b"(pid 73)", b"(pid 74)"),
                          log.replace(b"uid 2000", b"uid 0"), log.replace(b"status 0", b"status 1"),
                          log.replace(b"shell", b"init"), b""):
            with self.assertRaises(ValueError):
                verify_sd(malformed)

    def test_mounted_runtime_requires_distinct_read_only_devices_before_art(self):
        mounts = b"".join(f"EXT4-fs (loop{i}): mounted filesystem uuid ro without journal.\n".encode()
                          for i in range(3))
        art = (b"SVC_EXEC service 'art-test' pid 80 (uid 2000 gid 2000+0 context u:r:shell:s0) started; waiting...\n"
               b"Service 'art-test' (pid 80) exited with status 0 waiting took 9.001 seconds\n")
        verify_sd(mounts + art, mounted=True)
        for bad in (mounts.replace(b"loop2", b"loop1") + art, mounts.replace(b" ro ", b" rw ") + art,
                    art + mounts, mounts + art + b"received SIGSEGV", b"CANNOT LINK EXECUTABLE" + mounts + art):
            with self.assertRaises(ValueError):
                verify_sd(bad, mounted=True)

    def test_requirements(self):
        log = (b"VM Dalvik CPU armv7l\n"
               b"JIT added (kind=Osr) void ArtProbe.lambda$main$0()\n"
               b"Jumping to void ArtProbe.lambda$main$0()\n"
               b"Explicit concurrent copying GC freed 272B\n"
               b"ART ARM32 worker GC file CRC32 3065539711\n"
               b"VM exit 0\nAndroid child exited cleanly\nreboot: Restarting system\n")
        verify(log)
        for malformed in (log.replace(b"ArtProbe.", b"Library."),
                          log.replace(b"Jumping to", b"Compiling"),
                          log.replace(b"3065539711", b"3065539710"),
                          log.replace(b"VM exit 0", b"VM exit 256"),
                          log + b"MEMBARRIER_CMD_REGISTER_PRIVATE_EXPEDITED failed"):
            with self.assertRaises(ValueError):
                verify(malformed)

    def test_zygote_checks_each_child_and_parent(self):
        def fork(pid, uid, policy):
            return (f"ART filter {policy} pid {pid}\nART child {pid} uid {uid} started\n"
                    "JIT added (kind=Osr) void ZygoteProbe.warmUp()\n"
                    "Jumping to void ZygoteProbe.warmUp()\nVM Dalvik CPU armv7l\n"
                    "Explicit concurrent copying GC freed 4KB\n"
                    "ART ARM32 worker GC file CRC32 3065539711\n"
                    f"ART child {pid} finished\nART parent 5 reaped {pid}\n").encode()

        log = (b"ART parent 5 preload complete\n" + fork(7, 1000, "system") +
               fork(8, 10001, "app") + fork(9, 10002, "app") +
               b"VM exit 0\nAndroid child exited cleanly\nreboot: Restarting system\n")
        verify(log, zygote=True)
        for malformed in (log.replace(b"parent 5 reaped 8", b"parent 4 reaped 8"),
                          log.replace(b"pid 9", b"pid 8"),
                          log.replace(b"uid 10001", b"uid 10002"),
                          log.replace(b"filter system", b"filter app"),
                          log.replace(b"3065539711", b"3065539710", 1),
                          log.replace(b"Jumping to", b"Not jumping to", 1),
                          log.replace(fork(8, 10001, "app"), b"")):
            with self.assertRaises(ValueError):
                verify(malformed, zygote=True)
