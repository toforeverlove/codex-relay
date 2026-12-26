#!/bin/bash
set -eu
package_dir="$(cd "$(dirname "$0")" && pwd -P)"
exec /usr/bin/python3 -I -X utf8 "$package_dir/install.py" "$@"
