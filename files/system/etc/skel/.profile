# Non-interactive login shells and non-bash shells should not load .bashrc.
if [ -n "${PS1-}" ] && [ -n "${BASH_VERSION-}" ] && [ -r "${HOME}/.bashrc" ]; then
    . "${HOME}/.bashrc"
fi
