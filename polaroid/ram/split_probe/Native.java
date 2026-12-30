package org.mid4x10.splitprobe;

final class Native {
    static { System.loadLibrary("midabi"); }
    static native int pointerBits();
}
