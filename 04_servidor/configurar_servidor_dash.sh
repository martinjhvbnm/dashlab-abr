#!/bin/bash
# configurar_servidor_dash.sh: asigna la IP 10.10.10.1 a eth0 de la Raspberry servidor
# y la ruta hacia la red del cliente (10.10.20.0/24) a través de la red emulada.
set -e

echo "Configurando Raspberry servidor DASH..."

sudo ip link set eth0 up
sudo ip addr flush dev eth0
sudo ip addr add 10.10.10.1/24 dev eth0

sudo ip route replace 10.10.20.0/24 via 10.10.10.2 dev eth0

echo
echo "=== Direccion Ethernet ==="
ip -4 addr show eth0

echo
echo "=== Ruta hacia PC2 ==="
ip route get 10.10.20.1

echo
echo "Configuracion del servidor completada."
