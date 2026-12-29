"""Match a DownloadProvider insert during a private ARM content provider ANR."""
from pathlib import Path
import re
import sys

from check_anr import Missing, PrivateParser, one, process, stack, thread


def evidence(trace):
    if (trace.count("Subject: ") != 1
            or not trace.startswith("Subject: ContentProvider not responding\n")
            or not re.search(r"\n----- dumping ended at \d+\n?\Z", trace)):
        raise Missing("single complete provider ANR")
    pid, binder, body = process(trace, "android.process.media")
    name = one(r'^"(binder:' + pid + r'_[0-9a-fA-F]+)" [^\n]* Runnable\n'
               r'(?=(?:[ \t]+[^\n]*\n)*?  at com\.android\.providers\.downloads\.DownloadProvider\.insert\()',
               body, "runnable insert thread")
    worker = thread(body, name)
    stack(worker, "android.util.MemoryIntArray$1.createFromParcel(",
          "android.provider.Settings$NameValueCache.getStringForUser(",
          "android.app.DownloadManager.getRecommendedMaxBytesOverMobile(",
          "com.android.providers.downloads.DownloadInfo.getRequiredNetworkType(",
          "com.android.providers.downloads.Helpers.scheduleJob(",
          "com.android.providers.downloads.DownloadProvider.insert(",
          "android.content.ContentProviderNative.onTransact(")
    tid = one(r"\bsysTid=(\d+)\b", worker, "worker TID")
    cpu, wait = one(r"^  \| state=R schedstat=\( (\d+) (\d+) \d+ \)", worker, "scheduler")
    block = one(r"^  thread " + tid + r": [^\n]*\n((?:    [^\n]*\n)+)", binder, "binder thread")
    # IContentProvider.INSERT_TRANSACTION = FIRST_CALL_TRANSACTION + 2.
    flags, elapsed = one(r"^    incoming transaction \d+: [0-9a-f]+ from \d+:\d+ to "
                         + pid + ":" + tid + r" code 3 flags ([0-9a-f]+) [^\n]* elapsed (\d+)ms\b",
                         block, "incoming insert")
    if int(flags, 16) & 1:
        raise Missing("synchronous insert")
    return int(elapsed), int(cpu) // 1000000, int(wait) // 1000000


def main(argv=None):
    parser = PrivateParser(description=__doc__)
    parser.add_argument("anr", type=Path)
    args = parser.parse_args(argv)
    try:
        with args.anr.open("rb") as stream:
            raw = stream.read(32 * 1024 * 1024 + 1)
        if len(raw) > 32 * 1024 * 1024:
            raise Missing("trace too large")
        elapsed, cpu, wait = evidence(raw.decode(errors="replace").replace("\r\n", "\n"))
    except (Missing, OSError, ValueError):
        print("INCONCLUSIVE", file=sys.stderr)
        return 1
    print(f"MATCH DownloadProvider.insert elapsed_ms={elapsed} "
          f"thread_lifetime_cpu_ms={cpu} thread_lifetime_runqueue_ms={wait}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
