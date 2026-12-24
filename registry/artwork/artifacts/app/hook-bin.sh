# shellcheck shell=bash
# Claude Code can run hooks with an empty PATH, so these use bash builtins only.

ryugi_plugin_version() {
  local line rest manifest
  manifest="$1/package.json"
  [ -r "$manifest" ] || manifest="$1/.codex-plugin/plugin.json"
  [ -r "$manifest" ] || return 1
  while IFS= read -r line || [ -n "$line" ]; do
    case "$line" in
      '  "version"'*)
        rest="${line#*\"version\"}"
        rest="${rest#*\"}"
        rest="${rest%%\"*}"
        [ -n "$rest" ] || return 1
        printf '%s\n' "$rest"
        return 0
        ;;
    esac
  done < "$manifest"
  return 1
}

# Reads a dirs.json about this home into ryugi_said_*. The CLI and the hub write one field per line.
ryugi_read_dirs() {
  local line rest
  ryugi_said_data="" ryugi_said_state="" ryugi_said_home="" ryugi_said_pid=""
  [ -f "$1" ] && [ -r "$1" ] || return 1
  while IFS= read -r line || [ -n "$line" ]; do
    rest="${line#*: }"
    rest="${rest%,}"
    rest="${rest#\"}"
    rest="${rest%\"}"
    case "$line" in
      '  "data": '*) ryugi_said_data="$rest" ;;
      '  "state": '*) ryugi_said_state="$rest" ;;
      '  "home": '*) ryugi_said_home="$rest" ;;
      '  "pid": '*) ryugi_said_pid="$rest" ;;
    esac
  done < "$1"
  # A path JSON had to escape is left to the programs that parse JSON.
  case "$ryugi_said_data$ryugi_said_state" in *\\*) return 1 ;; esac
  case "$ryugi_said_data" in /*) ;; *) return 1 ;; esac
  case "$ryugi_said_state" in /*) ;; *) return 1 ;; esac
  [ "$ryugi_said_home" = "${HOME:-}" ]
}

# Only a place nothing but the user writes to may say where binaries are run from. A project
# cannot: its files, links included, come with a clone.
ryugi_recorded_dirs() {
  ryugi_read_dirs "${XDG_CONFIG_HOME:-${HOME:-}/.config}/ryugi/dirs.json" && [ -d "$ryugi_said_data" ]
}

# /tmp is shared: the directory and the record both have to be this user's own.
ryugi_hub_dirs() {
  local runtime="${RYUGI_RUNTIME_DIR:-/tmp/ryugi-$UID}"
  [ -d "$runtime" ] && [ ! -L "$runtime" ] && [ -O "$runtime" ] && [ -O "$runtime/dirs.json" ] || return 1
  ryugi_read_dirs "$runtime/dirs.json" || return 1
  case "$ryugi_said_pid" in '' | *[!0-9]*) return 1 ;; esac
  kill -0 "$ryugi_said_pid" 2> /dev/null
}

# Sets ryugi_data_dir and ryugi_state_dir in the order of userDirsOf in the CLI's
# src/core/server/user-dirs.ts; tests/user-dirs-cases.json holds both to it.
ryugi_user_dirs() {
  local home="${HOME:-}" store data="" state="" used
  store="$home/.artideck"
  if [ ! -d "$store" ] && [ -d "$home/.ryugi" ]; then store="$home/.ryugi"; fi
  ryugi_data_dir="$store" ryugi_state_dir="$store"
  case "${OSTYPE:-}" in msys* | cygwin* | win32*) return 0 ;; esac
  case "${XDG_DATA_HOME:-}" in /*) data="${XDG_DATA_HOME%/}/artideck" ;; esac
  case "${XDG_STATE_HOME:-}" in /*) state="${XDG_STATE_HOME%/}/artideck" ;; esac
  if ryugi_hub_dirs || ryugi_recorded_dirs; then
    ryugi_data_dir="$ryugi_said_data" ryugi_state_dir="$ryugi_said_state"
    return 0
  fi
  for used in .artideck/server .artideck/projects .ryugi/server .ryugi/projects; do
    if [ -d "$home/$used" ]; then return 0; fi
  done
  # shellcheck disable=SC2034 # hooks/session-start reads the state directory
  ryugi_data_dir="${data:-$store}" ryugi_state_dir="${state:-$store}"
}

ryugi_user_store() {
  [ -n "${ryugi_data_dir:-}" ] || ryugi_user_dirs
  printf '%s\n' "$ryugi_data_dir"
}

ryugi_dev_plugin() {
  local line rest link
  link="${RYUGI_DEV_LINK:-$(ryugi_user_store)/dev.json}"
  [ -r "$link" ] || return 1
  while IFS= read -r line || [ -n "$line" ]; do
    case "$line" in
      '  "plugin": "'*)
        rest="${line#  \"plugin\": \"}"
        rest="${rest%\"*}"
        [ -n "$rest" ] || return 1
        printf '%s\n' "$rest"
        return 0
        ;;
    esac
  done < "$link"
  return 1
}

ryugi_hook_bin() {
  local version candidate dev
  if [ -n "${RYUGI_HOOK_BIN:-}" ]; then
    [ -f "$RYUGI_HOOK_BIN" ] && [ -x "$RYUGI_HOOK_BIN" ] || return 1
    printf '%s\n' "$RYUGI_HOOK_BIN"
    return 0
  fi
  [ -n "${ryugi_data_dir:-}" ] || ryugi_user_dirs
  if dev="$(ryugi_dev_plugin)"; then
    candidate="$dev/hook/target/release/adeck-hook"
    if [ -f "$candidate" ] && [ -x "$candidate" ]; then
      printf '%s\n' "$candidate"
      return 0
    fi
  fi
  candidate="$1/hook/target/release/adeck-hook"
  if [ -f "$candidate" ] && [ -x "$candidate" ]; then
    printf '%s\n' "$candidate"
    return 0
  fi
  version="$(ryugi_plugin_version "$1")" || return 1
  # adeck reads this line, and looks for ryugi_user_dirs, to tell how old a plugin is.
  candidate="$(ryugi_user_store)/hook/$version/adeck-hook"
  if [ -f "$candidate" ] && [ -x "$candidate" ]; then
    printf '%s\n' "$candidate"
    return 0
  fi
  return 1
}
