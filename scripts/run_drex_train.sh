#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "$0")/.."
root=$(pwd -P)
out=$(mktemp -d "$root/artifacts/train/drex-int8-seed0-2min-XXXXXXXX")
printf 'Results: %s\n' "$out"

# Optionally wait for the separate weights downloader, never rerun it implicitly.
if [[ $# -eq 1 ]]; then
    code=$(docker wait "$1")
    if [[ $code != 0 ]]; then
        printf 'Download failed (exit %s); no GPU runs.\n' "$code" >&2
        exit 1
    fi
fi

image=$(docker image inspect gga-drex:local --format '{{.Id}}')
printf '%s\n' "$image" > "$out/image-id.txt"
common=(docker run --rm --gpus all --network none --shm-size=1g
    -e GGA_SEED=0 -e HF_HUB_OFFLINE=1 -e TRANSFORMERS_OFFLINE=1
    --mount "type=bind,src=$root/models/drex-max-v1,dst=/weights,readonly"
    --mount "type=bind,src=$root/src,dst=/app/src,readonly"
    --mount "type=bind,src=$root/data/competition,dst=/app/data/competition,readonly"
    --mount "type=bind,src=$root/data/splits-v1/train,dst=/games,readonly")

printf 'Smoke test: one image on GPU\n'
"${common[@]}" "$image" python -m gga_agent.drex_agent > "$out/smoke.json" 2> "$out/smoke.stderr.log"
for game in terraform cat_out sopwith_back; do
    printf 'Playing %s\n' "$game"
    "${common[@]}" "$image" python -m gga_agent.play_split --game "$game" --minutes 2 \
        --agent /app/src/gga_agent/drex_agent.py > "$out/$game.json" 2> "$out/$game.stderr.log"
    python3 -c 'import json,sys; r=json.load(open(sys.argv[1])); print(r); sys.exit(0 if r["status"] == "ok" and r["steps"] and r.get("score") is not None else 1)' "$out/$game.json"
done
printf 'Finished all three train episodes.\n'
