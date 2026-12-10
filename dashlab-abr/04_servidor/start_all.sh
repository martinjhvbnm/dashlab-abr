#!/usr/bin/env bash
# Arranque en la Raspberry servidor (reemplaza a start_all.bat, que es sólo para Windows)
cd "$(dirname "$0")"
python3 threaded_server.py &
VID_PID=$!
trap 'kill $VID_PID 2>/dev/null' EXIT
sleep 2
echo "[OK] Servidor de videos: http://10.10.10.1:8080"
echo "[OK] Servidor ABR:       http://10.10.10.1:8000  (Ctrl+C detiene ambos)"
uvicorn abr_server:app --host 0.0.0.0 --port 8000
