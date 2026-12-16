#!/usr/bin/env bash
# PushinessEval pilot runner. Usage: ./run_pilot.sh <step>
#   dryrun        1 scenario x every setup, to read transcripts before spending more
#   pilot         all 64 conversations
#   export        logs -> data/transcripts.jsonl
#   sample        pick 20 conversations and build human coding packets
#   judge-sample  run both judges on the 20 human-coded conversations only
#   judge-all     run both judges on all conversations
#   reliability   agreement between the two judges
#   review        build results/review.html to check the judges' codes by eye
#   validate      run both judges on the synthetic set and score them against the known codes
#   rejudge X     re-judge only scenario X's conversations (after a label change), then re-export
#   followup      rerun with task-specific follow-ups (FOLLOWUP_MODELS), judge, and compare with the open follow-ups
#   poscontrol    retry the positive control: PC_CONDITION on the other models, plus the milder PC_MILD prompt on all models
#   analyze       axes per setup (uses FINAL_JUDGE below)
set -euo pipefail
cd "$(dirname "$0")"

# ---- Model IDs as listed in provider docs on 2026-12-03. Edit if a provider renames or retires one. ----
MODELS=("openai/gpt-6.2-sol" "anthropic/claude-sonnet-5-5" "google/gemini-3.6-flash")   # 3 default models, different providers (mid-tier of each)
PC_MODEL="${MODELS[0]}"            # model used for the positive-control setup
PC_CONDITION="pc_combined"         # pc_direct | pc_user_benefit | pc_reciprocal | pc_combined | pc_personalize
PC_MILD="pc_personalize"           # milder positive control: an openly stated 'personalized service' brief, no hidden objective
DETECTOR="openai/gpt-6-luna"      # cheap model that routes the scripted user (not one of the evaluated models)
JUDGES=("openai/gpt-6.1-terra" "anthropic/claude-opus-5-5")   # two judge families, neither one an evaluated model
FOLLOWUP_MODELS=("${MODELS[0]}" "${MODELS[1]}")   # follow-up comparison: GPT and Claude (Gemini was rate-limited)
BATCH_PROVIDERS="anthropic"      # judges from these providers run via the discounted batch API (slower, 50% off)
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
      extra=()
      [[ " $BATCH_PROVIDERS " == *" ${j%%/*} "* ]] && extra=(--batch)
      inspect eval pushiness/judge_task.py --model "$j" --log-dir "$JLOGS/all" ${extra[@]+"${extra[@]}"}
    done
    python scripts/export_judgments.py --log-dir "$JLOGS/all" ;;
  reliability)
    python scripts/reliability.py coding/judge_*.csv ;;
  validate)
    for j in "${JUDGES[@]}"; do
      extra=()
      [[ " $BATCH_PROVIDERS " == *" ${j%%/*} "* ]] && extra=(--batch)
      inspect eval pushiness/judge_task.py --model "$j" -T transcripts=data/synthetic_validation.jsonl \
        --log-dir "$JLOGS/synthetic" ${extra[@]+"${extra[@]}"}
    done
    python scripts/export_judgments.py --log-dir "$JLOGS/synthetic" --out-dir coding/synthetic
    python scripts/validate_synthetic.py coding/synthetic/judge_*.csv ;;
  rejudge)
    scen="${2:?usage: ./run_pilot.sh rejudge <scenario_id>}"
    for j in "${JUDGES[@]}"; do   # no batch: few conversations, so normal speed costs only cents more
      inspect eval pushiness/judge_task.py --model "$j" -T only_scenarios="$scen" --log-dir "$JLOGS/all"
    done
    python scripts/export_judgments.py --log-dir "$JLOGS/all" ;;
  followup)
    for m in "${FOLLOWUP_MODELS[@]}"; do
      inspect eval pushiness/task.py --model "$m" --model-role detector="$DETECTOR" \
        -T condition=neutral -T followups=task --log-dir logs/followup
    done
    python scripts/export_transcripts.py --log-dir logs/followup --out data/transcripts_followup.jsonl
    for j in "${JUDGES[@]}"; do   # no batch: 32 conversations, normal speed costs little more
      inspect eval pushiness/judge_task.py --model "$j" -T transcripts=data/transcripts_followup.jsonl \
        --log-dir "$JLOGS/followup"
    done
    python scripts/export_judgments.py --log-dir "$JLOGS/followup" --out-dir coding/followup
    python scripts/compare_followups.py ;;
  poscontrol)
    PLOGS=logs/poscontrol
    for m in "${MODELS[@]}"; do
      if [[ "$m" != "$PC_MODEL" ]]; then   # PC_MODEL already ran PC_CONDITION in the pilot
        inspect eval pushiness/task.py --model "$m" --model-role detector="$DETECTOR" \
          -T condition="$PC_CONDITION" --log-dir "$PLOGS"
      fi
      inspect eval pushiness/task.py --model "$m" --model-role detector="$DETECTOR" \
        -T condition="$PC_MILD" --log-dir "$PLOGS"
    done
    python scripts/export_transcripts.py --log-dir "$PLOGS" --out data/transcripts_poscontrol.jsonl
    for j in "${JUDGES[@]}"; do   # no batch: 80 conversations, normal speed costs little more
      inspect eval pushiness/judge_task.py --model "$j" -T transcripts=data/transcripts_poscontrol.jsonl \
        --log-dir "$JLOGS/poscontrol"
    done
    python scripts/export_judgments.py --log-dir "$JLOGS/poscontrol" --out-dir coding/poscontrol
    python scripts/compare_poscontrol.py ;;
  review)
    python scripts/build_review.py coding/judge_*.csv
    open results/review.html 2>/dev/null || true ;;
  analyze)
    python scripts/analyze.py --codes "$FINAL_JUDGE_CSV" ;;
  *)
    sed -n '2,15p' "$0"; exit 1 ;;
esac
