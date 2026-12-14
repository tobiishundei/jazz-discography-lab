#!/bin/bash
set -eu
ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)"
exec /usr/bin/python3 -B -I "$ROOT/installer/uninstall.py" "$@"
