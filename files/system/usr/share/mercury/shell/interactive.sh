# Mercury interactive tool defaults shared by bash and zsh.
# Usage: . /usr/share/mercury/shell/interactive.sh <bash|zsh>
# Each tool is optional (installed via `kuiper add` or `kuiper preinstall`).
__mercury_shell="${1:-}"
case "${__mercury_shell}" in
bash|zsh) ;;
*)
    unset __mercury_shell
    return 0
    ;;
esac

if command -v starship >/dev/null 2>&1; then
    eval "$(starship init "${__mercury_shell}")"
fi

if command -v zoxide >/dev/null 2>&1; then
    eval "$(zoxide init "${__mercury_shell}")"
fi

if [ "${MISE_AUTO_ACTIVATE:-1}" != 0 ] && command -v mise >/dev/null 2>&1; then
    eval "$(mise activate "${__mercury_shell}")"
fi

if command -v eza >/dev/null 2>&1; then
    alias ls='eza --group-directories-first'
    alias ll='eza -l --group-directories-first --git'
    alias la='eza -la --group-directories-first --git'
fi

# Keep atuin last so its bash-preexec hook wraps the finalized PROMPT_COMMAND.
if command -v atuin >/dev/null 2>&1; then
    eval "$(atuin init "${__mercury_shell}")"
fi

unset __mercury_shell
