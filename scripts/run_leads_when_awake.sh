#!/bin/bash
# On the schedule in memory/schedule.json (launchd com.jobagent.leads), when the Mac is awake and online: one pass of
# scripts/loop.py. The loop skips work already done (fresh lead file, finished stages, budget reached), so most
# passes take a second; a pass stopped by sleep resumes at the unfinished stage.
cd "$(dirname "$0")/.." || exit 0
python3 scripts/job_schedule.py allowed leads || exit 0     # hours from memory/schedule.json
curl -s -o /dev/null --max-time 10 https://himalayas.app || exit 0  # not online yet; try again in 10 min
OUT=$(/usr/bin/caffeinate -i python3 scripts/loop.py 2>&1)
[ -n "$OUT" ] && echo "=== $(date) loop pass" && echo "$OUT"
exit 0
