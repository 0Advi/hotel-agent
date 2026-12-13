#!/bin/bash
# Play random hotel days against the local mock and print what went wrong.
#   ./stress_test.sh 1 2 3           seeds to play (notice type rotates)
#   SPEED=4 ./stress_test.sh 5       hotel minutes per real second (default 4)
cd "$(dirname "$0")"
KINDS=(pipe inspector cleaner lift power)
for SEED in "$@"; do
  KIND=${KINDS[$((SEED % 5))]}
  D=/tmp/hotel_stress_$SEED; rm -rf "$D"; mkdir -p "$D"
  python3 mock_server.py --speed "${SPEED:-4}" --seed "$SEED" --flaky 0.08 --notice "$KIND" --random --port 8799 > "$D/mock.log" 2>&1 &
  MP=$!; sleep 1
  HOTEL_API_BASE=http://127.0.0.1:8799/api/hotel/v1 HOTEL_API_KEY=test python3 agent.py --once --run-dir "$D/run" > "$D/agent.out" 2>&1
  curl -s http://127.0.0.1:8799/score > "$D/score.json"; kill $MP 2>/dev/null; wait $MP 2>/dev/null
  python3 - "$SEED" "$KIND" "$D/score.json" <<'PY'
import json, sys
seed, kind, f = sys.argv[1:]
s = json.load(open(f))
bad = {k: v for k, v in s.items() if k in ("arrivals_bad", "comments_bad", "clean_late", "dirty_cleaner_in_occupied",
       "reply_bad", "repair_late", "notice_bad", "unanswered", "over_4h_dirty", "unrepaired") and v}
print(f"seed {seed} ({kind} notice): housed {s['arrivals_ok']}, comments ok {s['comments_ok']}, replies ok {s['reply_ok']}, "
      f"repairs ok {s['repair_ok']} | problems: {bad or 'none'}")
PY
done
