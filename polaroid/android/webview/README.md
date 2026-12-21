# Optional WebView zygote retry for Android 17

The MID4X10 QEMU guest hit a socket timeout during WebView startup. The
framework closed the failed child, then dereferenced it in
`WebViewZygote.getProcess()`. This killed `system_server` during the
background call from `SystemImpl.ensureZygoteStarted()`.

This patch targets AOSP `frameworks/base` revision
`94b4c163b7dfe5ce3607f7bb8456f9573f7de57d`. It changes framework code
for **every product built from that checkout**. Use a separate VM build
tree. WebView remains enabled. No provider, APK or socket protocol changes
are required.

## Run the regression test first

From this directory, point `AOSP` at the unmodified Android source root.
The test requires Linux x86-64, Python 3.9+, Git and the tree's prebuilt
JDK 21. It copies three source files into private temporary directories,
applies the patch only to the second copy and removes both copies on exit.
Use `--tmpdir` to select an existing scratch directory outside both trees
if the default `/tmp` is unsuitable.

```sh
python3 -B check_webview.py --aosp "$AOSP"
```

The baseline must reproduce the null dereference. The patched run must
finish with `PASS`. The test compiles the full `WebViewZygote` class and
the relevant launch and socket methods from `Process` and `ZygoteProcess`.
It uses stub Android services and a Java `DataInputStream` that can throw
`IOException("Try again")`. It checks the complete preload command, timeout
restoration, a new child and socket after failure, two callers sharing one
successful child, provider replacement and a later request after exhaustion.
The test does not start Android, execute a real WebView provider or measure
VM timing.

## Behavior

- When the configured timeout equals the stock 15 seconds, the WebView
  preload socket uses the hardware timeout multiplier capped at four.
  A normal device keeps 15 seconds. The slow VM gets 60 seconds per attempt.
  Other configured values take precedence. The shared setting is unchanged.
  These limits apply to socket I/O. Connection setup takes additional time.
- On an I/O failure, close and kill the failed child and retry the entire
  launch once. The existing lock serializes callers. After a second failure
  the asynchronous warmup gets a null result. A later request can start again.
  A failed foreground launch throws `IllegalStateException` to the existing
  `ProcessList` runtime exception handlers, which may stop the requesting
  package. There is no fallback to a less isolated process.
- `WebViewZygoteInit` writes 1 for successful provider preload and 0 for
  failure. Stock WebView ignored both replies. The patched WebView accepts
  1 and discards a failed child on 0 without retrying a provider error.
  The next request can retry. Check provider compatibility before deployment.
- Managed `AppZygoteInit` also writes 1 when the class loader exists. The
  legacy Java `preloadApp` returns true for 0 and false for 1. Its caller
  in `AppZygote` ignores that value. Tests pin both return values and the
  global timeout on both source copies. The native service path is untouched.

## Apply to the dedicated VM checkout

Run these commands from this directory after the host test passes. Check
that the three target files have no unrelated edits first.

```sh
patch_file="$PWD/webview-retry.patch"
git -C "$AOSP/frameworks/base" apply --check --whitespace=error-all "$patch_file"
git -C "$AOSP/frameworks/base" apply --whitespace=error-all "$patch_file"
git -C "$AOSP/frameworks/base" diff --check
```

Rebuild the VM framework and system image together. In a fresh guest verify
that the same `system_server` survives warmup, a real WebView renderer starts
and a test page renders. A child log reporting `Application preload done`
alone cannot confirm that the parent received the reply. A successful
standalone Java test does not establish a successful boot.

To remove this optional change before rebuilding the VM, use
`git -C "$AOSP/frameworks/base" apply --reverse --check "$patch_file"`
and then repeat with `--reverse` alone if the patch is still intact.


## ARMv7 image check

The separate MID4X10 build completed the system image target. After
expanding the sparse image, e2fsck passed and the extracted
`/system/framework/framework.jar` matched the product output byte for
byte. The SDK dexdump disassembly showed WebViewZygote invoking
`ZygoteProcess.preloadWebViewApp`, the provider error and retry messages,
and the hardware timeout multiplier in the dedicated method. This
checks packaging only. Use `--dw-stock-preload` in the DW desktop
test to leave the shell override unset. Verify provider startup and a
real page separately before drawing conclusions about the runtime.

## ARM guest without the shell override

The patched single-CPU DW LVDS run passed the child warmup check through
user unlock. Replay the private guest.log and tee.log from polaroid with
`DW_WEBVIEW_LOGS=/private/run python3 -B -m unittest test_monitor_slot.SlotTest.test_dw_webview_warmup`.
This requires a single WebView child, matching process IDs for its startup,
provider and completion messages, and a later USER_UNLOCKED from the AMS
server. A shell override, provider error or retry invalidates this clean
startup sample. It cannot establish that the parent received the reply,
that recovery from a timeout worked, or that a page rendered.

## Local page on the patched ARM guest

A fresh one-core DW LVDS run included the local MidWebProbe APK and no
shell timeout override. The original system_server completed the user 0
boot broadcast. The final focused launcher and brightness checks passed.
The earlier status bar was still DRAW_PENDING, so the complete early-home
test failed. After the final window observation Android started and bound
the isolated WebView renderer for the probe. The same probe main thread
reported the provider, DOM_OK and PASS DOM_PIXELCOPY in order. The interval
from START to PASS was about 229 seconds of guest time. No PixelCopy
errors or mismatched samples were reported.

Replay this private control from polaroid, using the merged serial guest.log
with brief boot logs and UID/threadtime probe events plus the matching tee.log:

```sh
DW_WEB_PAGE_LOGS=/private/page python3 -B -m unittest test_monitor_slot.SlotTest.test_webview_page_after_boot
```

This checks local HTML and window pixels only. The run did not exercise
a socket timeout, retry, network page, Chrome or YouTube.
