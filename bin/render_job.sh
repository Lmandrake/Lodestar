#!/usr/bin/env bash
# Render one committed job template into ~/Library/LaunchAgents for THIS deployment, and print
# where it landed. The one place every installer goes through, so there is exactly one answer to
# "what does this job's path resolve to here".
#
#   bin/render_job.sh com.lodestar.sync            # -> $HOME/Library/LaunchAgents/...plist
#   bin/render_job.sh com.lodestar.sync /tmp/x     # -> an explicit destination (review, tests)
#
# Why a render and not a `cp`: the committed `sync/*.plist` files carry @TOKEN@ placeholders
# rather than one person's absolute paths (ticket LODESTAR_GENERALIZE_WHOLE_SYSTEM_FOR_ITS_
# SECOND_HUMAN). Every installer used to refuse unless $HOME matched a literal in the plist;
# that refusal was the specification for this.
#
# bin/lib/jobtemplate.py does the work and REFUSES on an unresolved token or a render that does
# not parse under plistlib/expat -- `plutil -lint` alone accepts a bare `--` inside an XML
# comment that expat rejects (measured 2026-11-10, four installed jobs, presenting as a broken
# health checker). So no caller needs its own lint step.
set -euo pipefail

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
LABEL="${1:?usage: render_job.sh <launchd label> [destination]}"
DEST="${2:-$HOME/Library/LaunchAgents/$LABEL.plist}"

mkdir -p "$(dirname "$DEST")"
python3 "$REPO/bin/lib/jobtemplate.py" "$LABEL" --out "$DEST" >/dev/null
echo "$DEST"
