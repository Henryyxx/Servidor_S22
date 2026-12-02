#!/bin/bash
# mcp-call.sh — llama una herramienta del MCP del S22 (solo lectura).
# Uso: mcp-call.sh <herramienta> [argumentos-json]
#        mcp-call.sh list   -> lista las herramientas disponibles
# El token se lee de ~/servidor/control-center-data/mcp.token en cada
# llamada; nunca se guarda en este script ni se muestra.
set -e
TOOL="${1:?Uso: mcp-call.sh <herramienta> [argumentos-json]}"
if [ "$TOOL" = "list" ]; then
  PAYLOAD='{"jsonrpc":"2.0","id":1,"method":"tools/list"}'
else
  ARGS="$2"
  if [ -z "$ARGS" ]; then ARGS='{}'; fi
  PAYLOAD=$(python3 -c 'import json,sys; print(json.dumps({"jsonrpc":"2.0","id":1,"method":"tools/call","params":{"name":sys.argv[1],"arguments":json.loads(sys.argv[2])}}))' "$TOOL" "$ARGS")
fi
TOKEN="$(cat ~/servidor/control-center-data/mcp.token)"
curl -sk -m 30 -X POST https://100.82.177.72:8766/mcp \
  -H "Content-Type: application/json" \
  -H "Accept: application/json, text/event-stream" \
  -H "Authorization: Bearer $TOKEN" \
  -d "$PAYLOAD"
