# Login shells reset PATH; restore the persistent toolchain for the agent.
# Never add mutable agent-owned directories to a root shell's PATH.
if [ "$(id -u)" -ne 0 ]; then
  export PATH="$MISE_DATA_DIR/shims:/home/linuxbrew/.linuxbrew/bin:/home/linuxbrew/.linuxbrew/sbin:$PATH"
fi
