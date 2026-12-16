"""One TCP segment as printed by `tcpdump -n -tttt`."""
from dataclasses import dataclass


@dataclass(frozen=True)
class Segment:
    time: float
    source: str
    destination: str
    flags: str
    length: int
