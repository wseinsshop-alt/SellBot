#!/usr/bin/env bash
# Run with bash from any directory. The preview must not contact a server.
set -euo pipefail
cd "$(dirname "$0")/.."
export NO_COLOR=1 LC_ALL=C.UTF-8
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
[[ $preview == *'План установки'* && $preview == *'│'* && $preview != *'запущен'* ]]
[[ $compact == *'05/05'* && $compact != *'│'* ]]
# Keep copyable shell commands on one line even when the terminal wraps them.
while IFS= read -r line; do
  [[ $line == '  sudo '* || $line == '  ssh '* || ${#line} -le 28 ]]
done <<<"$compact"
# Exercise the public CLI without connecting to the host's systemd.
(
  mock_dir=$(mktemp -d)
  trap 'rm -rf -- "$mock_dir"' EXIT
  export PATH="$mock_dir:$PATH"
  cat > "$mock_dir/systemctl" <<'STUB'
#!/usr/bin/env bash
[[ $2 == *.service ]] || exit 91
case $1 in
  is-active) echo "${MOCK_STATE:-active}" ;;
  is-enabled) echo enabled ;;
  start|restart|stop) echo "action $*" ;;
  *) exit 92 ;;
esac
STUB
  printf '%s\n' '#!/usr/bin/env bash' 'echo "logs $*"' > "$mock_dir/journalctl"
  chmod +x "$mock_dir/"*
  [[ $(bash install.sh --status) == *'shop-bot.service'*'active'*'enabled'* ]]
  if MOCK_STATE=inactive bash install.sh --status >/dev/null; then exit 1; fi
  [[ $(bash install.sh --logs) == 'logs -u shop-bot.service -n 50 --no-pager' ]]
  for verb in start stop restart; do
    [[ $(bash install.sh "--$verb") == "action $verb shop-bot.service" ]]
  done
  if bash install.sh --stop --start >/dev/null 2>&1; then exit 1; fi
  switched=$(printf '6\n2\n2\n0\n' | bash install.sh --menu)
  [[ $switched == *'logs -u h1reward.service -n 50 --no-pager'* ]]
  result=$(printf '4\nno\n5\nда\n0\n' | bash install.sh --menu)
  [[ $result != *'action stop'* && $result == *'action restart shop-bot.service'* ]]
)

echo 'SellBot · проверка установщика пройдена'
