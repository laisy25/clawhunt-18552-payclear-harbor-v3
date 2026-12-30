#!/bin/bash
set -u

mkdir -p /logs/verifier

if [ "$(ls /sys/class/net)" != "lo" ]; then
  echo "network isolation check failed" >&2
  echo 0 > /logs/verifier/reward.txt
  exit 0
fi

if [ -e /app/src/sitecustomize.py ] || [ -e /app/src/sitecustomize ] || [ -e /app/src/usercustomize.py ] || [ -e /app/src/usercustomize ]; then
  echo "unexpected sitecustomize/usercustomize in solver source" >&2
  echo 0 > /logs/verifier/reward.txt
  exit 0
fi

cd /
if python /tests/run_verifier.py; then
  echo 1 > /logs/verifier/reward.txt
else
  echo 0 > /logs/verifier/reward.txt
fi
