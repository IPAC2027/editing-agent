#!/bin/bash
# ---------------------------------------------------------------------------
# JACoW review desk — double-click to start.
#
# For editors: double-click this file. A browser window opens with the papers
# you have taken from the chief editor's desk. The first time, this window asks
# for the chief's address and join code (the chief's page shows both).
# When you are finished, close this window.
#
# Chief editor: run  aiagent serve [FOLDER] --event N  instead (see the guide).
# The first time you run it, it may take a minute to set itself up.
# ---------------------------------------------------------------------------

cd "$(dirname "$0")" || exit 1

echo ""
echo "  Starting the JACoW review desk…"
echo ""

run_with_uv() { uv run --quiet python main.py; }
run_with_python() {
  for candidate in python3 python; do
    if command -v "$candidate" >/dev/null 2>&1; then
      "$candidate" main.py
      return $?
    fi
  done
  return 127
}

if command -v uv >/dev/null 2>&1; then
  run_with_uv
else
  run_with_python
fi
STATUS=$?

if [ $STATUS -ne 0 ]; then
  echo ""
  echo "  ---------------------------------------------------------------"
  echo "  The review desk could not start."
  echo ""
  echo "  This usually means Python is not installed yet, or the tool's"
  echo "  own packages have not been set up on this computer."
  echo ""
  echo "  Send this whole window to whoever set the tool up for you —"
  echo "  the lines above say what went wrong."
  echo "  ---------------------------------------------------------------"
  echo ""
  echo "  Press Return to close this window."
  read -r _
fi
