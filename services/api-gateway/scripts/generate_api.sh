#!/usr/bin/env bash
# Generate Python Flask server from OpenAPI spec.
# Run from repo root or from services/api-gateway.
set -e
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
GATEWAY_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"
OPENAPI_FILE="$GATEWAY_DIR/openapi/openapi.yaml"
OUTPUT_DIR="$GATEWAY_DIR/openapi_server"

if [[ ! -f "$OPENAPI_FILE" ]]; then
  echo "OpenAPI file not found: $OPENAPI_FILE"
  exit 1
fi

echo "Generating Python Flask server from $OPENAPI_FILE into $OUTPUT_DIR"
docker run --rm \
  -v "$GATEWAY_DIR:/local" \
  openapitools/openapi-generator-cli generate \
  -i "/local/openapi/openapi.yaml" \
  -g python-flask \
  -o "/local/openapi_server"

echo "Done. Generated code in $OUTPUT_DIR"
