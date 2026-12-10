#!/usr/bin/env python3
"""
analizar_captura.py
===================

Calcula el consumo medio y el throughput activo de una plataforma de streaming a partir
de capturas de Wireshark exportadas en CSV (Archivo > Exportar disecciones de paquetes).

Uso
---
    python analizar_captura.py captura1.csv captura2.csv ... [--ip 192.168.1.20] [--ignorar-inicio 30]
"""
import argparse
import csv
import sys
from collections import defaultdict
from pathlib import Path

import numpy as np
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt


# --------------------------------------------------------------------------
# Lectura de la captura
# --------------------------------------------------------------------------
def leer(ruta):
    """Lee un CSV de Wireshark y devuelve (tiempo, origen, destino, bytes) por paquete."""
    with open(ruta, newline="", encoding="utf-8-sig", errors="replace") as f:
        filas = list(csv.DictReader(f))
    if not filas:
        sys.exit(f"{ruta}: CSV vacío")
    col = {k.lower().strip(): k for k in filas[0]}
    falta = [c for c in ("time", "source", "destination", "length") if c not in col]
    if falta:
        sys.exit(f"{ruta}: faltan columnas {falta}. Exporta con las columnas por defecto de Wireshark.")
    datos = []
    for r in filas:
        try:
            datos.append((float(r[col["time"]]), r[col["source"]], r[col["destination"]], int(r[col["length"]])))
        except ValueError:
            continue
    return datos


# --------------------------------------------------------------------------
# Análisis del tráfico
# --------------------------------------------------------------------------
def analizar(ruta, ip, ignorar_inicio, umbral_activo, carpeta_graf):
    """Calcula el tráfico por segundo hacia el cliente, sus indicadores y la gráfica de la captura."""
    datos = leer(ruta)
    recibido = defaultdict(int)
    for _, _, dst, ln in datos:
        recibido[dst] += ln
    cliente = ip or max(recibido, key=recibido.get)

    # Se descartan los orígenes que aportan menos del 2 % del tráfico (DNS, telemetría)
    por_origen = defaultdict(int)
    for _, src, dst, ln in datos:
        if dst == cliente:
            por_origen[src] += ln
    total = sum(por_origen.values())
    servidores = {s for s, b in por_origen.items() if b >= 0.02 * total}

    t0 = min(t for t, *_ in datos)
    por_seg = defaultdict(int)
    for t, src, dst, ln in datos:
        if dst == cliente and src in servidores:
            por_seg[int(t - t0)] += ln * 8
    if not por_seg:
        sys.exit(f"{ruta}: no hay tráfico hacia {cliente}")

    ini, fin = min(por_seg) + ignorar_inicio, max(por_seg)
    serie = np.array([por_seg.get(s, 0) for s in range(ini, fin + 1)]) / 1e6  # Mbps por segundo
    if serie.size == 0:
        sys.exit(f"{ruta}: la captura es más corta que --ignorar-inicio")
    activos = serie[serie >= umbral_activo * serie.max()]

    res = {"archivo": Path(ruta).name, "cliente": cliente, "servidores": len(servidores),
           "duracion_s": serie.size, "consumo_medio_mbps": serie.mean(),
           "throughput_activo_mbps": activos.mean(), "mediana_mbps": np.median(serie),
           "p90_mbps": np.percentile(serie, 90), "max_mbps": serie.max(),
           "seg_activos_pct": 100 * activos.size / serie.size}

    fig, ax = plt.subplots(figsize=(10, 3.5))
    ax.plot(np.arange(serie.size) + ini, serie, lw=1, color="#1f8fd6")
    ax.axhline(res["consumo_medio_mbps"], color="#d6479a", ls="--", label=f"consumo medio {res['consumo_medio_mbps']:.2f} Mbps")
    ax.axhline(res["throughput_activo_mbps"], color="#12a67c", ls=":", label=f"throughput activo {res['throughput_activo_mbps']:.2f} Mbps")
    ax.set_xlabel("Tiempo (s)")
    ax.set_ylabel("Mbps")
    ax.set_title(f"Tráfico recibido — {res['archivo']}", loc="left")
    ax.legend(frameon=False)
    fig.tight_layout()
    fig.savefig(carpeta_graf / f"{Path(ruta).stem}_throughput.png", dpi=200)
    plt.close(fig)
    return res


# --------------------------------------------------------------------------
# Programa principal
# --------------------------------------------------------------------------
def main():
    """Procesa las capturas indicadas y guarda el resumen en resultados_captura/."""
    ap = argparse.ArgumentParser(description="Bitrate medio de una plataforma de streaming desde capturas de Wireshark")
    ap.add_argument("capturas", nargs="+", help="CSV exportados desde Wireshark")
    ap.add_argument("--ip", default=None, help="IP del equipo que reproduce (si no, la que más bytes recibe)")
    ap.add_argument("--ignorar-inicio", type=int, default=0,
                    help="Segundos iniciales a descartar (arranque y menús)")
    ap.add_argument("--umbral-activo", type=float, default=0.10,
                    help="Un segundo cuenta como 'descargando' si supera esta fracción del máximo (def. 0.10)")
    a = ap.parse_args()

    carpeta = Path("resultados_captura")
    carpeta.mkdir(exist_ok=True)
    filas = [analizar(c, a.ip, a.ignorar_inicio, a.umbral_activo, carpeta) for c in a.capturas]

    print(f"\n{'Captura':<28}{'Dur(s)':>7}{'Consumo':>10}{'Activo':>9}{'Mediana':>9}{'P90':>8}{'Máx':>8}")
    for r in filas:
        print(f"{r['archivo'][:27]:<28}{r['duracion_s']:>7}{r['consumo_medio_mbps']:>10.2f}"
              f"{r['throughput_activo_mbps']:>9.2f}{r['mediana_mbps']:>9.2f}{r['p90_mbps']:>8.2f}{r['max_mbps']:>8.2f}")
    consumo = np.array([r["consumo_medio_mbps"] for r in filas])
    activo = np.array([r["throughput_activo_mbps"] for r in filas])
    print(f"\nMEDIA DE {len(filas)} CAPTURA(S):")
    print(f"  Consumo medio de la plataforma : {consumo.mean():.2f} Mbps (desv. {consumo.std(ddof=1) if len(filas) > 1 else 0:.2f})")
    print(f"  Throughput activo (ancho banda): {activo.mean():.2f} Mbps (desv. {activo.std(ddof=1) if len(filas) > 1 else 0:.2f})")
    print(f"  Cliente detectado: {filas[0]['cliente']}  |  gráficas en: {carpeta.resolve()}")

    with open(carpeta / "resumen_capturas.csv", "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=list(filas[0]))
        w.writeheader()
        for r in filas:
            w.writerow({k: (round(v, 3) if isinstance(v, float) else v) for k, v in r.items()})


if __name__ == "__main__":
    main()
