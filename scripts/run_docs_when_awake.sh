#!/bin/bash
# Document Agent on the Mac, on the schedule in memory/schedule.json and whenever a request lands: makes documents for jobs waiting for them,
# sending the prompts to Claude one at a time (the claude command, on your own plan).
# Started by launchd (com.jobagent.docs) once you load it.
cd "$(dirname "$0")/.." || exit 0
export PATH="$HOME/.local/bin:/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/Library/TeX/texbin:$PATH"
python3 scripts/job_schedule.py allowed documents || exit 0     # hours from memory/schedule.json
STALE=$(( $(python3 scripts/job_schedule.py get mac.documents.stale_lock_minutes) * 60 ))
N=$(python3 scripts/job_schedule.py get mac.documents.jobs_per_run)
LOCK="/tmp/jobagent-docs.lock"
if [ -e "$LOCK" ] && [ $(( $(date +%s) - $(stat -f %m "$LOCK") )) -lt $STALE ]; then exit 0; fi
touch "$LOCK"
echo "=== $(date) document agent"
/usr/bin/caffeinate -i python3 scripts/doc_agent.py auto-queue --limit $N
rm -f "$LOCK"
