#!/bin/sh
# Assemble a clean copy of the app for hosting (no resumes, keys, certificates, databases or model weights).
#   sh deploy/make_deploy.sh [target-dir]      default: ../reportloom-demo
set -e
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
OUT="${1:-$ROOT/../reportloom-demo}"
mkdir -p "$OUT"
# keep the target's .git, replace everything else
find "$OUT" -mindepth 1 -maxdepth 1 ! -name .git -exec rm -rf {} +

cp "$ROOT"/deploy/render/* "$OUT"/
mkdir -p "$OUT/backend" "$OUT/frontend"

tar -C "$ROOT/backend" \
    --exclude='.env' --exclude='.cache' --exclude='__pycache__' --exclude='*.pyc' --exclude='.pytest_cache' \
    --exclude='*.sqlite3' --exclude='certs' --exclude='*.pem' --exclude='scripts/models' -cf - . | tar -C "$OUT/backend" -xf -
tar -C "$ROOT/frontend" \
    --exclude='node_modules' --exclude='.next' --exclude='out' --exclude='certs' --exclude='*.pem' \
    --exclude='tsconfig.tsbuildinfo' -cf - . | tar -C "$OUT/frontend" -xf -

# the container is Linux: no carriage returns in the shell script
tr -d '\r' < "$OUT/start.sh" > "$OUT/start.sh.tmp" && mv "$OUT/start.sh.tmp" "$OUT/start.sh"
printf '__pycache__/\n*.pyc\n.env\n*.sqlite3\nnode_modules/\n.next/\nout/\n' > "$OUT/.gitignore"
echo "Deploy files written to $OUT"
