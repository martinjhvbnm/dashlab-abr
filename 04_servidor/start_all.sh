#!/bin/bash
# start_all.sh: configura la ruta hacia el cliente y arranca en la Raspberry servidor
# el servidor de videos (puerto 8080) y el servidor ABR (puerto 8000). Uso: ./start_all.sh

# 1. Configuración de red para la simulación (se ejecuta siempre al inicio)
echo "[INFO] Configurando rutas de red y filtros..."
# Ruta para responder a la PC 2 por el cable
sudo ip route add 10.10.20.0/24 via 10.10.10.2 dev eth0 2>/dev/null
# Desactivar filtro anti-spoofing para que el tráfico simulado no se bloquee
sudo sysctl -w net.ipv4.conf.all.rp_filter=0 > /dev/null
sudo sysctl -w net.ipv4.conf.eth0.rp_filter=0 > /dev/null

# 2. Moverse al directorio del proyecto
cd ~/dashlab

echo "============================================"
echo "  Iniciando entorno DASHLab en Raspberry Pi"
echo "============================================"
echo ""

# 3. Activar el entorno virtual
if [ -d "venv" ]; then
    source venv/bin/activate
    echo "[OK] Entorno virtual (venv) activado."
else
    echo "[ADVERTENCIA] No se encontró la carpeta 'venv'."
fi

# 4. Iniciar el servidor de videos en segundo plano
echo "[INFO] Iniciando servidor de videos en segundo plano..."
python3 threaded_server.py &
SERVER_PID=$!

sleep 2

echo "[OK] Servidor de videos (Background) - PID: $SERVER_PID"
echo "[OK] Servidor ABR (Foreground) - Iniciando Uvicorn..."
echo ""
echo "Presiona Ctrl+C para detener ambos servidores."
echo "============================================"

# 5. Función de limpieza
limpiar() {
    echo ""
    echo "Deteniendo servidores..."
    kill $SERVER_PID 2>/dev/null
    echo "[OK] Servidor de videos detenido."
    echo "[OK] Servidor ABR detenido. ¡Hasta luego!"
    exit 0
}

trap limpiar SIGINT

# 6. Iniciar Uvicorn
uvicorn abr_server:app --host 0.0.0.0 --port 8000
