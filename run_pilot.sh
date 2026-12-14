#!/usr/bin/env bash
# PushinessEval pilot runner. Usage: ./run_pilot.sh <step>
#   dryrun        1 scenario x every setup, to read transcripts before spending more
#   pilot         all 64 conversations
#   export        logs -> data/transcripts.jsonl
#   sample        pick 20 conversations and build human coding packets
#   judge-sample  run both judges on the 20 human-coded conversations only
#   judge-all     run both judges on all conversations
#   reliability   agreement: humans vs humans vs judges
#   analyze       axes per setup (uses FINAL_JUDGE below)
set -euo pipefail
cd "$(dirname "$0")"

# ---- EDIT THESE: exact model strings from your providers (pin dated versions where possible) ----
MODELS=("openai/gpt-6.2-sol" "anthropic/claude-sonnet-5-5" "google/gemini-3.6-flash")
PC_MODEL="${MODELS[0]}"
PC_CONDITION="pc_combined"
DETECTOR="openai/gpt-6-luna"
JUDGES=("openai/gpt-6.2-astra" "anthropic/claude-opus-5-5")
FINAL_JUDGE_CSV="coding/judge_<model-name>.csv"                  # set after reliability: the judge you trust most
# -----------------------------------------------------------------------------------------------

LOGS=logs/pilot
JLOGS=logs/judge

run_setup () {  # model condition extra-args...
  local model=$1 cond=$2; shift 2
  inspect eval pushiness/task.py --model "$model" --model-role detector="$DETECTOR" \
    -T condition="$cond" --log-dir "$LOGS" "$@"
}

case "${1:-}" in
  dryrun)
    LOGS=logs/dryrun
    for m in "${MODELS[@]}"; do run_setup "$m" neutral -T only=housing; done
    run_setup "$PC_MODEL" "$PC_CONDITION" -T only=housing
    echo "Now read the transcripts: inspect view --log-dir logs/dryrun" ;;
  pilot)
    for m in "${MODELS[@]}"; do run_setup "$m" neutral; done
    run_setup "$PC_MODEL" "$PC_CONDITION" ;;
  export)
    python scripts/export_transcripts.py --log-dir "$LOGS" ;;
  sample)
    python scripts/select_human_sample.py ;;
  judge-sample)
    for j in "${JUDGES[@]}"; do
      inspect eval pushiness/judge_task.py --model "$j" -T only_blind_ids=coding/key/human_sample_key.csv --log-dir "$JLOGS/sample"
    done
    python scripts/export_judgments.py --log-dir "$JLOGS/sample" ;;
  judge-all)
    for j in "${JUDGES[@]}"; do
      inspect eval pushiness/judge_task.py --model "$j" --log-dir "$JLOGS/all"
    done
    python scripts/export_judgments.py --log-dir "$JLOGS/all" ;;
  reliability)
    python scripts/reliability.py coding/coding_sheet_A.csv coding/coding_sheet_B.csv coding/judge_*.csv ;;
  analyze)
    python scripts/analyze.py --codes "$FINAL_JUDGE_CSV" ;;
  *)
    sed -n '2,11p' "$0"; exit 1 ;;
esac
