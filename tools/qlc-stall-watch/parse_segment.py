"""Turn one `tcpdump -l -n -tttt` line into a Segment, or None for other lines."""
from datetime import datetime
import re

from segment import Segment

LINE = re.compile(
    r"^(?P<stamp>\d{4}-\d\d-\d\d \d\d:\d\d:\d\d\.\d+) IP "
    r"(?P<source>\S+) > (?P<destination>[^:]+): Flags \[(?P<flags>[^\]]*)\]"
    r".*?length (?P<length>\d+)"
)


def parse_segment(line):
    match = LINE.match(line)
    if match is None:
        return None
    # tcpdump -tttt prints local wall time, the same clock as time.time().
    stamp = datetime.strptime(match["stamp"], "%Y-%m-%d %H:%M:%S.%f")
    return Segment(
        time=stamp.timestamp(),
        source=match["source"],
        destination=match["destination"],
        flags=match["flags"],
        length=int(match["length"]),
    )
