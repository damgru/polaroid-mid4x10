import java.io.BufferedReader;
import java.io.DataInputStream;
import java.io.File;
import java.io.FileInputStream;
import java.io.FileOutputStream;
import java.io.FileReader;
import java.util.Arrays;
import java.util.TimeZone;
import java.util.zip.CRC32;

/** Standalone dex workload for a disposable ARM guest. */
public final class ArtProbe {
    private static volatile byte[] result;

    public static void main(String[] args) throws Exception {
        String vm = System.getProperty("java.vm.name");
        String arch = System.getProperty("os.arch");
        System.out.println("VM " + vm + " CPU " + arch);
        if (!"Dalvik".equals(vm) || !"armv7l".equals(arch)) {
            throw new AssertionError("Unexpected VM or CPU");
        }
        if (args.length == 1 && "mounted".equals(args[0])) {
            checkModules();
        }
        Thread worker = new Thread(() -> {
            byte[][] live = new byte[32][];
            for (int i = 0; i < 2048; i++) {
                byte[] block = new byte[16384];
                for (int j = 0; j < block.length; j += 64) {
                    block[j] = (byte) (i + j / 64);
                }
                live[i % live.length] = block;
            }
            result = live[31];
        });
        worker.start();
        worker.join();
        System.gc();
        File file = new File("/data/local/tmp/art-test.bin");
        if (file.exists()) {
            checkFile(file);
            result[0] ^= (byte) 0xff;
        }
        try (FileOutputStream stream = new FileOutputStream(file)) {
            stream.write(result);
            stream.getFD().sync();
        }
        checkFile(file);
        CRC32 crc = new CRC32();
        crc.update(result);
        System.out.println("ART ARM32 worker GC file CRC32 " + crc.getValue());
    }

    private static void checkModules() throws Exception {
        for (String module : new String[] {"runtime", "i18n", "tzdata"}) {
            boolean found = false;
            try (BufferedReader input = new BufferedReader(new FileReader("/proc/self/mounts"))) {
                String line;
                while ((line = input.readLine()) != null) {
                    if (line.startsWith("/dev/block/loop") &&
                            line.contains(" /apex/com.android." + module + " ext4 ro,")) {
                        found = true;
                    }
                }
            }
            if (!found) {
                throw new AssertionError("Missing APEX payload " + module);
            }
        }
        TimeZone zone = TimeZone.getTimeZone("Europe/Warsaw");
        for (String library : new String[] {"runtime/bin/linker", "runtime/lib/bionic/libc.so",
                "i18n/lib/libicuuc.so"}) {
            boolean mapped = false;
            try (BufferedReader input = new BufferedReader(new FileReader("/proc/self/maps"))) {
                String line;
                while ((line = input.readLine()) != null) {
                    if (line.endsWith(" /apex/com.android." + library)) {
                        mapped = true;
                        break;
                    }
                }
            }
            if (!mapped) {
                throw new AssertionError("Missing APEX mapping " + library);
            }
        }
        if (zone.getOffset(1704067200000L) != 3600000 || zone.getOffset(1719792000000L) != 7200000) {
            throw new AssertionError("Unexpected Warsaw offsets");
        }
    }

    private static void checkFile(File file) throws Exception {
        byte[] copy = new byte[result.length];
        try (DataInputStream stream = new DataInputStream(new FileInputStream(file))) {
            stream.readFully(copy);
            if (stream.read() != -1 || !Arrays.equals(copy, result)) {
                throw new AssertionError("File mismatch");
            }
        }
    }
}
