#!/bin/bash
# start_ns3.sh: arranque manual e interactivo de NS-3 (con traza, sin traza o traza con mínimo
# de 2 Mbps); guarda cada prueba en results/<traza>/. Para las campañas automáticas se usa dashlab-ns3.

cd ~/ns-3.48/ || exit 1

# =========================================================
# Configuración inicial de los cables
# =========================================================
echo "[INFO] Limpiando IPs y configurando cables (eth0 y eth1)..."
sudo ip addr flush dev eth0 2>/dev/null
sudo ip addr flush dev eth1 2>/dev/null
sudo nmcli device set eth0 managed no 2>/dev/null
sudo nmcli device set eth1 managed no 2>/dev/null
sudo ip link set eth0 up
sudo ip link set eth1 up
sudo ip link set eth0 promisc on
sudo ip link set eth1 promisc on
sudo ethtool -K eth0 gro off 2>/dev/null

echo ""
echo "=========================================="
echo "   Modo de ejecución ns-3"
echo "=========================================="
echo "   1) CON traza HSDPA (realista)"
echo "   2) SIN traza (300 Mbps fijo, 900 s)"
echo "   3) CON traza HSDPA amigable (mín 2 Mbps)"
echo "   4) Ver pruebas guardadas"
echo "=========================================="
read -p "Selecciona [1/2/3/4]: " mode

case "$mode" in
    1) CARPETA="hsdpa";       ARGS="--UseTrace=1 --TraceFile=traces/hsdpa.txt --DataRate=300Mbps" ;;
    2) CARPETA="sin_traza";   ARGS="--UseTrace=0 --DataRate=300Mbps --NoTraceDuration=900" ;;
    3) CARPETA="hsdpa_min2";  ARGS="--UseTrace=1 --TraceFile=traces/hsdpa_min2.txt --DataRate=300Mbps" ;;
    4)
        echo ""
        if [ ! -d results ]; then echo "Todavía no hay pruebas guardadas."; exit 0; fi
        for d in results/*/; do
            [ -d "$d" ] || continue
            n=$(ls "$d"*.csv 2>/dev/null | wc -l)
            echo "== ${d%/}  ($n pruebas)"
            ls -lh "$d" | awk 'NR>1 {printf "   %-45s %6s  %s %s %s\n", $9, $5, $6, $7, $8}'
        done
        exit 0
        ;;
    *) echo "Opción inválida. Saliendo."; exit 1 ;;
esac

# =========================================================
# Nombre de la prueba
# =========================================================
echo ""
echo "Nombre de la prueba (ej.: control_400, bola_1, pensieve_2, comyco_3)"
read -p "Nombre: " NOMBRE
NOMBRE=$(echo "$NOMBRE" | tr ' ' '_' | tr -cd 'A-Za-z0-9_-')
[ -z "$NOMBRE" ] && NOMBRE="prueba"

FECHA=$(date +%Y%m%d_%H%M%S)
DESTINO="results/$CARPETA"
mkdir -p "$DESTINO"
BASE="$DESTINO/${FECHA}_${NOMBRE}"
CSV="$BASE.csv"
LOG="$BASE.log"

echo ""
echo "=========================================="
echo "  Traza:  $CARPETA"
echo "  Prueba: $NOMBRE"
echo "  CSV:    $CSV"
echo "  Log:    $LOG"
echo "=========================================="
echo "  Cuando salga '>>> Carga el video y pulsa Play AHORA <<<'"
echo "  carga el video en el cliente y pulsa Play."
echo "  Al terminar el video: exporta el JSON y pulsa Ctrl+C aquí."
echo "=========================================="
echo ""

# Ctrl+C detiene ns-3 pero deja terminar el script para mostrar el resumen
trap 'echo ""; echo "[INFO] Deteniendo ns-3..."' INT

./ns3 run "scratch/dash $ARGS --CsvFile=$CSV" 2>&1 | tee "$LOG"

trap - INT
echo ""
echo "=========================================="
echo "  Prueba guardada:"
ls -lh "$CSV" "$LOG" 2>/dev/null | awk '{printf "   %s  %s\n", $5, $9}'
echo "  Muestras en el CSV: $(( $(wc -l < "$CSV" 2>/dev/null || echo 1) - 1 ))"
echo "=========================================="
