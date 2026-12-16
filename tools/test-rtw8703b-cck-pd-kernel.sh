#!/usr/bin/env bash
# Runs the real rtw88 CCK packet-detection path of patches 0020 and 0021 under
# KUnit on 32-bit ARM in QEMU, then checks that deliberate breakages fail it.
# It needs Docker and network access for packages and the mainline commit.
# It proves driver integration against fake registers, not radio behaviour.
set -euo pipefail

repo=$(cd "$(dirname "$0")/.." && pwd)
exec docker run --rm -v "$repo:/p:ro" debian:trixie \
	bash /p/tools/rtw8703b-cck-pd-kunit/in-container.sh
