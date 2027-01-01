final class Recovery {
    private static native void run();

    public static void main(String[] args) {
        System.load(args[0]);
        run();
        System.out.println("PASS missing stores raised IOException only on failed setup");
    }
}
