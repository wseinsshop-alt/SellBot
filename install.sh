#!/usr/bin/env bash
# SellBot installer/updater: Ubuntu 24.04, Python 3.12, systemd.
set -Eeuo pipefail
umask 077

accent='' second='' bold='' green='' red='' reset=''
if [[ -t 1 && -t 2 && ${TERM:-dumb} != dumb && ! -v NO_COLOR ]]; then
  accent=$'\033[1;32m' second=$'\033[1;33m'
  if [[ $TERM == *256color* || ${COLORTERM:-} == truecolor ]]; then
    accent=$'\033[38;5;48m' second=$'\033[38;5;221m'
  fi
  bold=$'\033[1m' green=$'\033[1;32m' red=$'\033[1;31m' reset=$'\033[0m'
fi

phases=(
  'Доступ к магазину'
  'Подготовка VPS'
  'Сборка магазина'
  'Смена версии'
  'Запуск SellBot'
)
hints=(
  'Токен и Telegram ID'
  'Пакеты Ubuntu'
  'Код и библиотеки'
  'Снимок базы при обновлении'
  'Служба systemd'
)

# Keep the installer self-contained for downloads and SSH sessions.
ui_width=${COLUMNS:-}
if [[ -z $ui_width && -t 1 ]] && ui_size=$(stty size 2>/dev/null <&1); then
  ui_width=${ui_size##* }
fi
if [[ $ui_width =~ ^[0-9]{1,4}$ ]] && (( 10#$ui_width > 0 )); then
  ui_width=$((10#$ui_width))
else
  ui_width=80
fi

banner() {
  printf '\n'
  if (( ui_width >= 60 )); then
    printf '  %s%s %s%s%s\n' "$accent" '▄▀▀▀ █▀▀▀ █   █  ' "$second" '█▀▀▄ ▄▀▀▄ ▀▀█▀▀' "$reset"
    printf '  %s%s %s%s%s\n' "$accent" '▀▀▀▄ █▀▀  █   █  ' "$second" '█▀▀▄ █  █   █' "$reset"
    printf '  %s%s %s%s%s\n' "$accent" '▄▄▄▀ █▄▄▄ █▄▄ █▄▄' "$second" '█▄▄▀ ▀▄▄▀   █' "$reset"
    printf '  %s%s%s   /   %s\n' "$bold" 'SellBot' "$reset" 'Магазин в Telegram'
    printf '  %s%s%s   ·   %s\n' "$second" "$1" "$reset" 'Python 3.12  ·  Ubuntu 24.04'
  else
    printf '  %s%s%s' "$accent" 'SellBot' "$reset"
    if (( ui_width < 32 )); then printf '\n  '; else printf '  ·  '; fi
    printf '%s%s%s\n' "$second" "$1" "$reset"
  fi
}

section() {
  printf '\n  %s◆%s  %s%s%s\n' "$accent" "$reset" "$bold" "$1" "$reset"
}

# The preview is a plan. The progress bar is for the running installer only.
preview_plan() {
  local LC_ALL=C.UTF-8 i total=${#phases[@]}
  section 'План установки'
  for ((i=0; i<total; i++)); do
    printf '  %s%02d/%02d%s  %s' "$accent" "$((i+1))" "$total" "$reset" "${phases[i]}"
    if (( ui_width >= 60 )); then
      printf '%*s%s│%s  %s' "$((22-${#phases[i]}))" '' "$second" "$reset" "${hints[i]}"
    fi
    printf '\n'
  done
}

stage() {
  local LC_ALL=C.UTF-8 i total=${#phases[@]}
  printf '\n  %s%02d/%02d%s  %s%s%s' "$accent" "$1" "$total" "$reset" "$bold" "${phases[$1-1]}" "$reset"
  if (( ui_width >= 48 )); then
    printf '%*s%s' "$((22-${#phases[$1-1]}))" '' "$second"
    for ((i=1; i<=total; i++)); do
      if (( i <= $1 )); then printf '━━'; else printf '┄┄'; fi
    done
    printf '%s' "$reset"
  fi
  printf '\n'
}

fail() {
  printf '\n  %s×%s  %s\n\n' "$red" "$reset" "$1" >&2
  exit 1
}

# Only package managers use this helper. Keep interactive prompts on the terminal.
task() {
  local label=$1 log code started=$SECONDS
  shift
  printf '    %s›%s  %s\n' "$second" "$reset" "$label"
  if [[ ${INSTALL_VERBOSE:-0} == 1 ]]; then
    "$@"
    return
  fi
  log=$(mktemp) || return 1
  if "$@" >"$log" 2>&1; then
    rm -f -- "$log"
    if (( SECONDS - started >= 5 )); then
      printf '    %s✓%s  %s с\n' "$green" "$reset" "$((SECONDS-started))"
    fi
  else
    code=$?
    printf '  %s×%s  %s (код %d)\n' "$red" "$reset" "$label" "$code" >&2
    tail -n 25 "$log" >&2
    rm -f -- "$log"
    return "$code"
  fi
}

commands() {
  section 'Управление на VPS'
  printf '  %s\n' 'sudo systemctl status shop-bot --no-pager' \
    'sudo journalctl -u shop-bot -n 30 -f'
  printf '\n'
}

next_steps() {
  section 'Первый запуск'
  printf '  %s01%s  /start в Telegram\n' "$accent" "$reset"
  printf '  %s02%s  Создайте товар.\n' "$accent" "$reset"
  printf '  %s03%s  Проверьте остаток.\n' "$accent" "$reset"
  commands
}

# These actions never enter the installer or download dependencies.
service_status() {
  local unit=$1 state boot
  state=$(systemctl is-active "$unit") || state=${state:-unknown}
  boot=$(systemctl is-enabled "$unit") || boot=${boot:-unknown}
  printf '  %-24s %s · автозапуск %s\n' "$unit" "$state" "$boot"
  [[ $state == active ]]
}

service_menu() {
  local unit=$1 choice action answer i
  local -a projects=(AutoReward H1Reward SellBot FunPay VPN-Watch AI-Chat)
  local -a units=(rust404promo h1reward shop-bot funpay-pulse vpn-watch ai-chat)
  while true; do
    printf '\n'
    service_status "$unit" || :
    printf '%s\n' '  1  Обновить статус    2  Журнал' \
      '  3  Запустить          4  Остановить' \
      '  5  Перезапустить      6  Выбрать службу' '  0  Выход'
    printf '  Выбор › '
    IFS= read -r choice || return 0
    case "$choice" in
      0) return 0 ;;
      1) continue ;;
      2) journalctl -u "$unit" -n 50 --no-pager || printf '  Журнал недоступен.\n'; continue ;;
      3) action=start ;;
      4) action=stop ;;
      5) action=restart ;;
      6)
        for i in "${!units[@]}"; do
          printf '  %d  %-12s ' "$((i+1))" "${projects[i]}"
          service_status "${units[i]}.service" 2>/dev/null || :
        done
        printf '  Номер службы (0 — назад) › '
        IFS= read -r choice || return 0
        if [[ $choice =~ ^[1-6]$ ]]; then unit="${units[choice-1]}.service"; fi
        continue ;;
      *) printf '  Выберите пункт от 0 до 6.\n'; continue ;;
    esac
    printf '  %s · %s — введите «да» для подтверждения › ' "$unit" "$action"
    IFS= read -r answer || return 0
    [[ $answer == да ]] || continue
    systemctl "$action" "$unit" || printf '  Действие не выполнено. Проверьте журнал.\n' >&2
  done
}

case ${1:-} in
  --menu|--status|--logs|--start|--stop|--restart)
    [[ $# == 1 ]] || fail 'Используйте одну команду управления.'
    unit_name=shop-bot.service
    case "$1" in
      --status) service_status "$unit_name" ;;
      --logs) journalctl -u "$unit_name" -n 50 --no-pager ;;
      --menu) service_menu "$unit_name" ;;
      *) systemctl "${1#--}" "$unit_name" ;;
    esac
    exit 0 ;;
esac

case "${1:-}" in
  --preview)
    [[ $# == 1 ]] || fail 'Используйте --preview отдельно.'
    banner 'ПРЕДПРОСМОТР'
    printf '  Без изменений на сервере.\n'
    printf '\n  Токен от @BotFather\n  Telegram ID владельца\n'
    preview_plan
    next_steps
    exit 0 ;;
  --help|-h)
    printf '%s\n' '  sudo bash install.sh --menu  Управление службами VPS' \
      '  --status  Состояние службы и автозапуск    --logs  Последние 50 строк журнала' \
      '  --start   Запустить    --stop  Остановить    --restart  Перезапустить'
    printf '%s\n' 'SellBot  /  Магазин в Telegram' '  sudo bash install.sh' '  При обновлении сохраняются токен и список владельцев.' \
      '  bash install.sh --preview    Пример без установки и без root' \
      '  INSTALL_VERBOSE=1            Полный вывод установки пакетов' \
      '  NO_COLOR=1                   Отключить цвет'
    exit 0 ;;
esac

[[ $# == 0 ]] || fail 'Неизвестный параметр. См. bash install.sh --help.'
export DEBIAN_FRONTEND=noninteractive NEEDRESTART_MODE=l
APP=/opt/shop-bot
DATA=/var/lib/sellbot
RELEASE_ROOT=/opt/sellbot/releases
UNIT=/etc/systemd/system/shop-bot.service
REF=${SELLBOT_REF:-main}
[[ $EUID -eq 0 ]] || { echo 'Запустите sudo bash install.sh.'; exit 1; }
exec 9>/var/lock/sellbot-install.lock
flock -n 9 || { echo 'Установка SellBot уже выполняется.'; exit 1; }
[[ $REF =~ ^[A-Za-z0-9._/-]+$ ]] || { echo 'Проверьте переменную SELLBOT_REF.'; exit 1; }
[[ -d /run/systemd/system ]] || { echo 'Нужен сервер с работающим systemd.'; exit 1; }
# shellcheck source=/dev/null
. /etc/os-release
[[ ${ID:-} == ubuntu && ${VERSION_ID:-} == 24.04 ]] || {
  echo 'Для установки нужна Ubuntu 24.04 с Python 3.12.'; exit 1;
}

mode='УСТАНОВКА'
[[ ! -f "$UNIT" ]] || mode='ОБНОВЛЕНИЕ'
banner "$mode"
stage 1
# Ask only on first installation. Existing secrets are reused during an update.
# Keep ownership and search permissions intact while the old service runs.
if [[ ! -d $DATA ]]; then install -d -m 700 "$DATA"; fi
install -d -m 755 "$RELEASE_ROOT"
if [[ ! -s $DATA/config.env ]]; then
  for candidate in "$APP/main/config.env" "$APP/config.env"; do
    if [[ -f $candidate ]] && grep -Eq '^BOT_TOKEN=.+$' "$candidate" && grep -Eq '^ADMIN_IDS=.+$' "$candidate"; then
      cp -- "$candidate" "$DATA/config.env"
      break
    fi
  done
fi
if [[ ! -s $DATA/config.env ]]; then
  [[ -r /dev/tty ]] || { echo 'Для ввода токена и ID откройте терминал или используйте ssh -t.'; exit 1; }
  printf '         ›  Ввод токена скрыт. Возьмите его у @BotFather.\n'
  while true; do
    read -rsp '  Токен бота  ›  ' bot_token </dev/tty || fail 'Ввод прерван.'
    printf '\n' >/dev/tty
    [[ $bot_token =~ ^[0-9]+:[A-Za-z0-9_-]{20,}$ ]] && break
    printf '  Проверьте формат токена и повторите ввод.\n' >&2
  done
  while true; do
    read -rp '  Telegram ID владельца  ›  ' admin_id </dev/tty || fail 'Ввод прерван.'
    # Equal-length digit strings avoid signed arithmetic overflow at 2^63.
    # shellcheck disable=SC2071
    if [[ $admin_id =~ ^[1-9][0-9]{0,18}$ ]] &&
       [[ ${#admin_id} -lt 19 || $admin_id < 9223372036854775808 ]]; then break; fi
    printf '  Укажите положительный числовой ID владельца.\n' >&2
  done
  printf 'BOT_TOKEN=%s\nADMIN_IDS=%s\n' "$bot_token" "$admin_id" >"$DATA/config.env"
  unset bot_token admin_id
else
  printf '         ›  Сохранены токен и список владельцев.\n'
fi
chmod 600 "$DATA/config.env"
stage 2
task 'Обновление списка пакетов' apt-get update
task 'Установка зависимостей' apt-get install -y python3.12 python3.12-venv curl ca-certificates
id shopbot >/dev/null 2>&1 || useradd --system --home "$DATA" --shell /usr/sbin/nologin shopbot
stamp=$(date -u +%Y%m%d-%H%M%S)-$$
release="$RELEASE_ROOT/$stamp"
archive=$(mktemp /tmp/sellbot-archive.XXXXXX)
mkdir -m 755 "$release"
trap 'rm -f -- "$archive"' EXIT
stage 3
task 'Загрузка архива с GitHub' curl --retry 3 --fail --silent --show-error --location "https://codeload.github.com/wseinsshop-alt/SellBot/tar.gz/$REF" -o "$archive"
tar -xzf "$archive" --strip-components=1 -C "$release"
[[ -f $release/main.py && -f $release/main/main.py && -f $release/requirements.txt ]] || {
  echo 'В скачанном архиве не хватает файлов проекта.'; exit 1;
}
python3.12 -m venv "$release/.venv"
task 'Установка библиотек Python' "$release/.venv/bin/python" -m pip install --no-cache-dir --disable-pip-version-check -r "$release/requirements.txt"
"$release/.venv/bin/python" -m py_compile "$release/main.py" "$release/main/main.py"
"$release/.venv/bin/python" -c 'import telegram, httpx, sqlite3, ssl, apscheduler'
chmod 755 /opt/sellbot "$RELEASE_ROOT"
# Keep the management entry point outside the service user’s writable tree.
install -m 0644 "$release/install.sh" /opt/sellbot/install.sh
chown -R shopbot:shopbot "$release"

was_active=0
systemctl is-active --quiet shop-bot && was_active=1
snapshot="$DATA/before-update-$stamp"
mkdir -m 700 "$snapshot"
[[ ! -f $UNIT ]] || cp -p -- "$UNIT" "$snapshot/shop-bot.service"
old_target=''
old_directory=''
if [[ -L $APP ]]; then old_target=$(readlink -f "$APP"); fi
switched=0
rollback() {
  code=$?
  trap - ERR
  if (( BASH_SUBSHELL )); then exit "$code"; fi
  if [[ $switched == 1 ]]; then
    systemctl stop shop-bot 2>/dev/null || true
    if [[ -L $APP ]]; then rm -f -- "$APP"; fi
    if [[ -n $old_target ]]; then ln -s -- "$old_target" "$APP";
    elif [[ -n $old_directory && -d $old_directory ]]; then mv -- "$old_directory" "$APP"; fi
    if [[ -f $snapshot/shop.db ]]; then
      rm -f -- "$DATA/shop.db-wal" "$DATA/shop.db-shm"
      cp -p -- "$snapshot/shop.db" "$DATA/shop.db"
    fi
    if [[ -f $snapshot/shop-bot.service ]]; then cp -p -- "$snapshot/shop-bot.service" "$UNIT";
    else rm -f -- "$UNIT"; fi
    chown -R shopbot:shopbot "$DATA"
    systemctl daemon-reload
  fi
  if [[ $was_active == 1 ]]; then systemctl start shop-bot 2>/dev/null || true; fi
  printf '\n  ×  Обновление прервано. Проверьте службу shop-bot.\n' >&2
  if [[ -f "$snapshot/shop.db" && $switched == 1 ]]; then printf '     Снимок базы   %s\n' "$snapshot" >&2; fi
  exit "$code"
}
trap rollback ERR
if [[ $was_active == 1 ]]; then systemctl stop shop-bot; fi

stage 4
# Snapshot live SQLite through the backup API after stopping its writer.
python3.12 - "$APP" "$DATA" "$snapshot" <<'PY'
import os, shutil, sqlite3, sys
from pathlib import Path
app, data, snapshot = map(Path, sys.argv[1:])
destination = data / 'shop.db'
legacy = app / 'main' / 'shop.db'
source = destination if destination.exists() else legacy
if source.exists():
    with sqlite3.connect(source) as src, sqlite3.connect(snapshot / 'shop.db') as dst:
        src.backup(dst)
    if not destination.exists():
        shutil.copy2(snapshot / 'shop.db', destination)
legacy_backups = app / 'main' / 'backups'
if legacy_backups.exists():
    shutil.copytree(legacy_backups, data / 'backups', dirs_exist_ok=True)
for item in data.rglob('*'):
    item.chmod(0o700 if item.is_dir() else 0o600)
PY
chown -R shopbot:shopbot "$DATA"
switched=1
if [[ -L $APP ]]; then rm -f -- "$APP";
elif [[ -e $APP ]]; then old_directory="$APP.before-$stamp"; mv -- "$APP" "$old_directory"; fi
ln -s -- "$release" "$APP"
cat >"$UNIT" <<'UNIT'
[Unit]
Description=SellBot Telegram Shop
After=network-online.target
Wants=network-online.target

[Service]
User=shopbot
Group=shopbot
WorkingDirectory=/opt/shop-bot
EnvironmentFile=/var/lib/sellbot/config.env
Environment=SELLBOT_DATA_DIR=/var/lib/sellbot
Environment=PYTHONDONTWRITEBYTECODE=1
ExecStart=/opt/shop-bot/.venv/bin/python -u /opt/shop-bot/main.py
Restart=on-failure
RestartSec=5
UMask=0077
NoNewPrivileges=true

[Install]
WantedBy=multi-user.target
UNIT
stage 5
systemctl daemon-reload
systemctl enable shop-bot
systemctl restart shop-bot
sleep 5
systemctl is-active --quiet shop-bot
[[ $(systemctl show shop-bot -p NRestarts --value) == 0 ]] || {
  echo 'При запуске процесс перезапустился.'; false;
}
trap - ERR
printf '\n  %s✓%s  SellBot  ·  служба shop-bot запущена\n' "$green" "$reset"
printf '     Данные   %s\n' "$DATA"
if [[ -f "$snapshot/shop.db" ]]; then
  printf '     Снимок   %s\n' "$snapshot"
fi
next_steps
