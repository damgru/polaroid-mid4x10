import java.io.DataInputStream;
import java.io.File;
import java.io.FileInputStream;
import java.io.FileOutputStream;
import java.util.Arrays;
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
