#!/usr/bin/env bash
# Run with bash from any directory. The preview must not contact a server.
set -euo pipefail
cd "$(dirname "$0")/.."
export NO_COLOR=1
bash -n install.sh
help=$(bash install.sh --help)
[[ $help == *--preview* ]]
preview=$(COLUMNS=80 bash install.sh --preview)
[[ $preview == *'ПРЕДПРОСМОТР'* && $preview == *'SellBot'* ]]
[[ $preview == *'05/05'* && $preview == *'journalctl -u shop-bot '* ]]
[[ $preview != *$'\033'* ]]
[[ $preview == *'ID владельца'* && $preview == *'/start'* ]]
compact=$(COLUMNS=28 bash install.sh --preview)
[[ $compact != *'█'* && $compact == *'SellBot'* ]]
if bash install.sh --preview --invalid >/dev/null 2>&1; then exit 1; fi
echo 'SellBot · проверка установщика пройдена'
