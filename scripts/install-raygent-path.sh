#!/usr/bin/env sh
set -eu

SCRIPT_DIR=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
REPO_ROOT=$(CDPATH= cd -- "$SCRIPT_DIR/.." && pwd)
BIN_DIR="$REPO_ROOT/.venv/bin"
RAYGENT_BIN="$BIN_DIR/raygent"

if [ ! -x "$RAYGENT_BIN" ]; then
  cat >&2 <<EOF
raygent launcher not found at:
  $RAYGENT_BIN

Refresh the repo environment first:
  cd "$REPO_ROOT"
  uv sync --group sdk-smoke --python 3.12
EOF
  exit 2
fi

if [ "${RAYGENT_SHELL_RC:-}" ]; then
  RC_FILE=$RAYGENT_SHELL_RC
elif [ "${SHELL:-}" ] && [ "$(basename -- "$SHELL")" = "bash" ]; then
  RC_FILE="$HOME/.bashrc"
else
  RC_FILE="$HOME/.zshrc"
fi

RC_DIR=$(dirname -- "$RC_FILE")
mkdir -p "$RC_DIR"
touch "$RC_FILE"

if grep -Fq "$BIN_DIR" "$RC_FILE"; then
  echo "raygent path is already present in $RC_FILE"
else
  {
    printf '\n# >>> raygent-tui source checkout >>>\n'
    printf 'export PATH="%s:$PATH"\n' "$BIN_DIR"
    printf '# <<< raygent-tui source checkout <<<\n'
  } >>"$RC_FILE"
  echo "added raygent path to $RC_FILE"
fi

cat <<EOF

Reload your shell config or open a new terminal:
  source "$RC_FILE"

Then verify:
  command -v raygent
  raygent doctor
EOF
