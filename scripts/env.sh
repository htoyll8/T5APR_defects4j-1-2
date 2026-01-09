#!/usr/bin/env bash
set -euo pipefail

source venv3.11/bin/activate

export DEFECTS4J_HOME=/home/ubuntu/defects4j
export PATH="$DEFECTS4J_HOME/framework/bin:$PATH"

# Optional: load OPENAI_API_KEY from ~/.bashrc or .env (don’t hardcode it)
if [[ -f .env ]]; then
  set -a
  source .env
  set +a
fi
