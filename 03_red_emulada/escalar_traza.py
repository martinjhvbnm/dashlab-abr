#!/usr/bin/env python3
"""Genera una traza con la misma forma que otra, pero con la media que se indique.

Uso:
    python escalar_traza.py traces/hsdpa.txt --media 3.5 -o traces/hsdpa_intermedia.txt
    python escalar_traza.py traces/hsdpa.txt --info          (solo muestra estadísticas)

La traza conserva la variabilidad real de la red (subidas, caídas, tramos lentos);
solo se multiplican todas las tasas por el mismo factor para que la media,
ponderada por el tiempo, sea la indicada. Formato: "tiempo_s tasa_Mbps" por línea.
"""
import argparse
import re
import sys

import numpy as np


def leer(ruta):
    t, v = [], []
    for linea in open(ruta, encoding="utf-8"):
        m = re.match(r"\s*([\d.]+)\s+([\d.]+)\s*$", linea)
        if m:
            t.append(float(m[1]))
            v.append(float(m[2]))
    if len(t) < 2:
        sys.exit(f"{ruta}: traza vacía o con formato incorrecto")
    t, v = np.array(t), np.array(v)
    d = np.diff(np.append(t, t[-1] + (t[-1] - t[-2])))  # duración de cada muestra
    return t, v, d


def stats(nombre, v, d):
    media = np.sum(v * d) / d.sum()
    print(f"{nombre}: duración {d.sum():.0f} s | media {media:.2f} Mbps | mín {v.min():.2f} | máx {v.max():.2f} | "
          f"<1 Mbps el {100 * d[v < 1].sum() / d.sum():.0f} % del tiempo")
    return media


def main():
    ap = argparse.ArgumentParser(description="Escala una traza de red a una media dada")
    ap.add_argument("traza")
    ap.add_argument("--media", type=float, help="Media deseada en Mbps")
    ap.add_argument("--minimo", type=float, default=0.0, help="Tasa mínima tras escalar (Mbps), opcional")
    ap.add_argument("-o", "--salida")
    ap.add_argument("--info", action="store_true", help="Solo mostrar estadísticas")
    a = ap.parse_args()

    t, v, d = leer(a.traza)
    media = stats("Original", v, d)
    if a.info:
        return
    if not a.media or not a.salida:
        sys.exit("Indica --media y -o (o usa --info)")

    nueva = v * (a.media / media)
    if a.minimo > 0:
        nueva = np.maximum(nueva, a.minimo)
        # reajuste fino para que la media siga siendo la pedida tras aplicar el mínimo
        for _ in range(20):
            m = np.sum(nueva * d) / d.sum()
            if abs(m - a.media) < 1e-4:
                break
            nueva = np.maximum(nueva * (a.media / m), a.minimo)
    with open(a.salida, "w", encoding="utf-8") as f:
        for ti, vi in zip(t, nueva):
            f.write(f"{ti:.3f} {vi:.6f}\n")
    stats("Nueva   ", nueva, d)
    print(f"Guardada en {a.salida}")


if __name__ == "__main__":
    main()
