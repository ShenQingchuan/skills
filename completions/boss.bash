# boss CLI 的 Bash 补全：子命令、选项和技能分类目录。
_boss_completion() {
  local cur prev command line
  local commands="kanban code service list-skills search-skills show-skill overview list-profiles doctor install-hooks link-claude-skills sync-skills build-system-prompt upgrade setup-runtime bun uv python node npm"
  COMPREPLY=()
  cur="${COMP_WORDS[COMP_CWORD]}"
  prev="${COMP_WORDS[COMP_CWORD - 1]}"
  command="${COMP_WORDS[1]}"

  if (( COMP_CWORD == 1 )); then
    if [[ "$cur" == -* ]]; then
      COMPREPLY=( $(compgen -W "-h --help" -- "$cur") )
    else
      COMPREPLY=( $(compgen -W "$commands" -- "$cur") )
    fi
    return
  fi

  case "$command" in
    kanban|code)
      if [[ "$prev" == "-p" || "$prev" == "--port" ]]; then
        return
      fi
      if [[ "$cur" == -* ]]; then
        COMPREPLY=( $(compgen -W "-p --port -h --help" -- "$cur") )
      else
        COMPREPLY=( $(compgen -W "stop" -- "$cur") )
        while IFS= read -r line; do
          COMPREPLY+=("$line")
        done < <(compgen -d -- "$cur")
      fi
      ;;
    service)
      if (( COMP_CWORD == 2 )); then
        if [[ "$cur" == -* ]]; then
          COMPREPLY=( $(compgen -W "-h --help" -- "$cur") )
        else
          COMPREPLY=( $(compgen -W "start stop restart status run logs uninstall" -- "$cur") )
        fi
        return
      fi
      case "${COMP_WORDS[2]}" in
        start|restart)
          if [[ "$prev" == "--at" || "$prev" == "--interval" ]]; then
            return
          fi
          COMPREPLY=( $(compgen -W "--at --interval --only-private --all -h --help" -- "$cur") )
          ;;
        status)
          COMPREPLY=( $(compgen -W "--json -h --help" -- "$cur") )
          ;;
        run)
          COMPREPLY=( $(compgen -W "--only-private --all -h --help" -- "$cur") )
          ;;
        logs)
          if [[ "$prev" == "-n" || "$prev" == "--lines" ]]; then
            return
          fi
          COMPREPLY=( $(compgen -W "-n --lines -h --help" -- "$cur") )
          ;;
        stop|uninstall)
          COMPREPLY=( $(compgen -W "-h --help" -- "$cur") )
          ;;
      esac
      ;;
    list-skills)
      while IFS= read -r line; do
        COMPREPLY+=("$line")
      done < <(command boss _complete skill-dirs "$cur" 2>/dev/null)
      ;;
    overview)
      if [[ "$cur" == -* ]]; then
        COMPREPLY=( $(compgen -W "--tree --json -i --interactive -h --help" -- "$cur") )
      else
        while IFS= read -r line; do
          [[ -n "$line" ]] && COMPREPLY+=("$line")
        done < <(command boss _complete profiles "$cur" 2>/dev/null)
      fi
      ;;
    search-skills)
      if [[ "$prev" == "--limit" ]]; then
        return
      fi
      COMPREPLY=( $(compgen -W "--limit -h --help" -- "$cur") )
      ;;
    doctor)
      COMPREPLY=( $(compgen -W "-s --skill --all --include-synced --strict -h --help" -- "$cur") )
      ;;
    install-hooks)
      if [[ "$prev" == "--client" ]]; then
        COMPREPLY=( $(compgen -W "all claude antigravity" -- "$cur") )
        return
      fi
      COMPREPLY=( $(compgen -W "--client --check -h --help" -- "$cur") )
      ;;
    link-claude-skills)
      COMPREPLY=( $(compgen -W "--replace-claude-skills -h --help" -- "$cur") )
      ;;
    build-system-prompt)
      COMPREPLY=( $(compgen -W "--replace-system-targets --no-link -h --help" -- "$cur") )
      ;;
    sync-skills)
      COMPREPLY=( $(compgen -W "--check --only-private -j --jobs -h --help" -- "$cur") )
      ;;
    upgrade)
      COMPREPLY=( $(compgen -W "--check -h --help" -- "$cur") )
      ;;
    setup-runtime)
      COMPREPLY=( $(compgen -W "-s --status -h --help" -- "$cur") )
      ;;
    bun|uv|python|node|npm)
      # 无候选时使用 Bash 默认补全，仍可方便地补全脚本路径。
      ;;

  esac
}

complete -o bashdefault -o default -F _boss_completion boss
