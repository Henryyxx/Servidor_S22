#!/data/data/com.termux/files/usr/bin/sh
exec 2>&1
cd "/data/data/com.termux/files/home/servidor/apps/mcp"
# El token vive en un archivo 600 fuera del arbol web; no se pone aqui.
export MCP_TOKEN_FILE="/data/data/com.termux/files/home/servidor/control-center-data/mcp.token"
# Herramienta pc_estado (consultas fijas a la PC por SSH): 0 la desactiva.
# export MCP_ENABLE_PC=0
export MCP_ENABLE_PC_EXEC=1
exec "/data/data/com.termux/files/home/servidor/control-center/.venv/bin/python" "/data/data/com.termux/files/home/servidor/apps/mcp/server.py"
