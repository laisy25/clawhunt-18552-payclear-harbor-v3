#!/bin/bash
set -euo pipefail

rm -rf /app/src/clearing
mkdir -p /app/src/clearing
cp -R /solution/clearing/. /app/src/clearing/
python -m compileall -q /app/src/clearing
