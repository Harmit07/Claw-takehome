#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
BUILD_DIR="$ROOT_DIR/build/lambda"
DIST_ZIP="$ROOT_DIR/dist/lambda.zip"

rm -rf "$BUILD_DIR" "$DIST_ZIP"
mkdir -p "$BUILD_DIR" "$ROOT_DIR/dist"

# Install dependencies compiled for AWS Lambda (Linux x86_64, Python 3.12)
python3 -m pip install \
  --requirement "$ROOT_DIR/requirements.txt" \
  --target "$BUILD_DIR" \
  --platform manylinux2014_x86_64 \
  --implementation cp \
  --python-version 3.12 \
  --only-binary=:all: \
  --upgrade

cp -R "$ROOT_DIR/app" "$BUILD_DIR/app"
find "$BUILD_DIR" -name "__pycache__" -type d -exec rm -rf {} +

(
  cd "$BUILD_DIR"
  zip -r9 "$DIST_ZIP" . >/dev/null
)

echo "Built $DIST_ZIP ($(du -h "$DIST_ZIP" | cut -f1))"
