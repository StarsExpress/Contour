# A `dsh` wrapper that says when a hook bridge cannot match the runtime.
#
# Source it from ~/.zshrc, after the line that puts `dsh` on PATH:
#
#     source /path/to/Contour/tools/hook-liveness/dsh.zsh
#
# The bridge package pins its DSH peers to one exact version, so a profile holding the bridge from
# one release mounts nothing on another: the hook rows go inactive and say nothing, which looks
# exactly like a hook with nothing to refuse. Every profile under ~/.dsh/profiles is checked, because
# a stale copy in one of them is enough to hide the hooks that profile would mount, and a repository
# cannot tell which profile launched it.
#
# Set DSH_HOOK_BRIDGE to check one package file instead, for a profile kept somewhere else.

# Wait for Enter only where the prompt can be seen and answered: both ends are terminals. A piped
# command keeps its input, and a run whose stderr goes to a file or a pipe never blocks on a prompt
# nobody could read. The answer is read into a local name, so the user's REPLY is left alone.
_dsh_hook_liveness_wait() {
  if [[ -t 0 && -t 2 ]]; then
    local answer

    read "?Press Enter to run anyway, Ctrl-C to cancel." answer
  fi
}

# Report every bridge that cannot match the runtime, then let the command run.
_dsh_hook_liveness_check() {
  emulate -L zsh

  local runtime="$(command dsh --version </dev/null 2>/dev/null)"
  local -a packages
  local -a problems
  local overridden=0

  if [[ -n "${DSH_HOOK_BRIDGE:-}" ]]; then
    packages=( "${DSH_HOOK_BRIDGE:A}" )
    overridden=1

  else
    # Match the directory, not the manifest, so a half-installed bridge or a dangling link stays in
    # the list and is reported as unreadable.
    packages=( $HOME/.dsh/profiles/*/node_modules/@deepseek-ai/dsh-hooks-claude-code(N) )
    packages=( ${^packages}/package.json )
  fi

  local package bridge label
  for package in "${packages[@]}"; do
    bridge="$(node -p 'require(process.argv[1]).version || ""' "$package" 2>/dev/null)"

    if (( overridden )); then
      label="$package"

    else
      label="${${${${package:h}:h}:h}:h:t}"
    fi

    if [[ -n "$runtime" && "$runtime" == "$bridge" ]]; then
      continue
    fi

    problems+=( "bridge=${bridge:-unreadable} (${label})" )
  done

  if (( ${#packages[@]} == 0 )); then
    problems+=( "bridge=unreadable (no profile holds a bridge)" )
  fi

  if (( ${#problems[@]} == 0 )); then
    return 0
  fi

  print -r -u2 -- "⚠️  DSH hook bridge mismatch: runtime=${runtime:-unreadable}; ${(j:; :)problems}. Hooks may not run."
  _dsh_hook_liveness_wait

  return 0
}

dsh() {
  _dsh_hook_liveness_check

  command dsh "$@"
}
