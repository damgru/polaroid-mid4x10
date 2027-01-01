final class Recovery {
    private static native void run();

    public static void main(String[] args) {
        System.load(args[0]);
        run();
        System.out.println("PASS primary store failures raised IOException and retry succeeded");
    }
}
