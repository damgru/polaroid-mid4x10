"""Track desk API requests the master has not answered yet.

A client segment longer than a masked empty WebSocket control frame (6 bytes)
opens a request; any master segment longer than an unmasked empty control
frame (2 bytes) answers every request pending on that connection, because
QLC+ can coalesce replies into one segment (the 2026-09-13 event sent two
replies in one 62-byte packet). An unsolicited master push would also count
as an answer. Segment lengths are a heuristic, not a WebSocket parser: a longer
control frame reads as a request, and a lost capture line can hide a reply. A
reset, a new SYN or the master's FIN ends the connection and forgets its
requests, after counting the data that FIN carries. The desk's own FIN does not:
on 2026-09-13 it closed its side first and the late reply still came.
"""

CLIENT_CONTROL_MAX = 6
MASTER_CONTROL_MAX = 2


class ReplyTracker:
    def __init__(self, master_port):
        self._suffix = "." + str(master_port)
        self._pending = {}
        self._reported = set()

    def observe(self, segment):
        """Record a segment; return (connection, request time) when it answers one."""
        to_master = segment.destination.endswith(self._suffix)
        connection = segment.source if to_master else segment.destination
        answered = None
        if to_master and segment.length > CLIENT_CONTROL_MAX:
            self._pending.setdefault(connection, segment.time)
        elif not to_master and segment.length > MASTER_CONTROL_MAX and connection in self._pending:
            answered = (connection, self._pending[connection])
            self._forget(connection)
        if set("RS") & set(segment.flags) or ("F" in segment.flags and not to_master):
            self._forget(connection)
        return answered

    def overdue(self, now, threshold):
        """Return (connection, request time) the first time a request outlives threshold."""
        for connection, since in self._pending.items():
            key = (connection, since)
            if now - since >= threshold and key not in self._reported:
                self._reported.add(key)
                return key
        return None

    def _forget(self, connection):
        since = self._pending.pop(connection, None)
        self._reported.discard((connection, since))
