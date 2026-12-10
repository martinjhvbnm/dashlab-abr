"""
generar_figuras_escalera.py
===========================

Genera las figuras del informe a partir de los resultados del analisis por
titulo de un video (archivos JSON producidos por el notebook de Colab).

Figuras generadas (se guardan con el nombre del video):

  <video>_envolvente_convexa.png   Puntos de prueba por resolucion, envolvente
                                   convexa y, opcionalmente, los escalones
                                   elegidos resaltados con un aro.
  <video>_escalera_bitrate.png     Escalera final, un escalon por barra, con su
                                   bitrate, VMAF y CRF.
  <video>_ejemplo_escalera.png     Ambas figuras en una sola imagen con los
                                   literales a) y b) (solo si GENERAR_COMBINADA
                                   es True).

Configuracion
-------------
El script no recibe argumentos por linea de comandos. Todos los parametros se
modifican en el bloque CONFIGURACION, ubicado al inicio del codigo:

  ARCHIVO_ANALISIS    JSON con los puntos de prueba y la envolvente convexa
                      (analysis.json).
  ARCHIVO_ESCALERA    JSON con la escalera elegida. Acepta dos formatos:
                      manifest.json (viser per-title deliver) o ladder.json
                      (notebook, metodo "propio").
  NOMBRE_VIDEO        Nombre que se usa en los titulos y en los archivos de
                      salida.
  CARPETA_SALIDA      Carpeta donde se guardan las figuras.
  TAMANO_FUENTE, DPI  Tamano de letra y resolucion de las imagenes.
  MOSTRAR_TITULO      Muestra u oculta el titulo de las figuras individuales.
  RESALTAR_ESCALONES  Marca los escalones sobre la envolvente convexa.
  GENERAR_COMBINADA   Genera tambien la figura compuesta con a) y b).

Los archivos de entrada deben estar en la misma carpeta que este script, y la
carpeta de salida se crea ahi mismo si no existe.

Ejecucion
---------
Requiere Python 3 y matplotlib. Una vez ajustada la configuracion:

    python generar_figuras_escalera.py
"""

import json
import sys
from pathlib import Path

import matplotlib

matplotlib.use("Agg")  # no abre ventanas, solo guarda archivos
import matplotlib.pyplot as plt
from matplotlib.ticker import AutoMinorLocator, MaxNLocator

# Un color por resolucion, el mismo en todas las figuras del informe.
COLORES = {1080: "#1f77b4", 720: "#ff7f0e", 480: "#2ca02c", 360: "#d62728"}
RESOLUCIONES = (1080, 720, 480, 360)


# --------------------------------------------------------------------------
# CONFIGURACION: modifica estos valores para cada video.
# Los archivos de entrada deben estar en la misma carpeta que este script.
# --------------------------------------------------------------------------
ARCHIVO_ANALISIS = "analysis.json"   # Archivo generado por viser per-title analyze
ARCHIVO_ESCALERA = "manifest_bar.json"  # manifest.json o ladder.json
NOMBRE_VIDEO = "BarScene"            # Nombre para los archivos de salida
CARPETA_SALIDA = "figuras"

TAMANO_FUENTE = 16
DPI = 200
MOSTRAR_TITULO = True
RESALTAR_ESCALONES = True
GENERAR_COMBINADA = True


# --------------------------------------------------------------------------
# Lectura de datos
# --------------------------------------------------------------------------
def leer_json(ruta):
    """Lee un JSON y da un mensaje claro si el archivo no existe."""
    ruta = Path(ruta)
    if not ruta.is_file():
        sys.exit(f"No se encontro el archivo: {ruta}")
    with open(ruta, encoding="utf-8") as f:
        return json.load(f)


def alto_de(texto):
    """Convierte '720p' en 720."""
    return int(str(texto).lower().rstrip("p"))


def cargar_analisis(ruta):
    """Devuelve (puntos, envolvente) con tuplas (bitrate, vmaf, alto) y (bitrate, vmaf)."""
    d = leer_json(ruta)
    try:
        puntos = [
            (p["bitrate"], p["vmaf"], p["resolution"]["height"]) for p in d["points"]
        ]
        envolvente = sorted(
            (p["bitrate"], p["vmaf"]) for p in d["hull"]["points"]
        )
    except KeyError as err:
        sys.exit(f"El analysis.json no tiene la estructura esperada. Falta la clave {err}.")
    return puntos, envolvente


def cargar_escalera(ruta):
    """Devuelve la escalera como lista de dicts, ordenada de menor a mayor bitrate."""
    d = leer_json(ruta)
    if "artifacts" in d:  # manifest.json de viser
        escalones = [
            {
                "resolucion": a["resolution"],
                "crf": a["crf"],
                "bitrate": a["target_bitrate"],
                "vmaf": a["target_vmaf"],
            }
            for a in d["artifacts"]
        ]
    elif "escalones" in d:  # ladder.json del notebook
        escalones = [
            {
                "resolucion": e["resolucion"],
                "crf": e["crf"],
                "bitrate": e["bitrate_kbps"],
                "vmaf": e["vmaf"],
            }
            for e in d["escalones"]
        ]
    else:
        sys.exit("No reconozco el formato de la escalera (se espera manifest.json o ladder.json).")
    return sorted(escalones, key=lambda e: e["bitrate"])


# --------------------------------------------------------------------------
# Utilidades de formato
# --------------------------------------------------------------------------
def coma(valor, decimales=1):
    """Formatea un numero con coma decimal, como se escribe en el informe."""
    return f"{valor:.{decimales}f}".replace(".", ",")


def estilo_ejes(ax, fuente):
    """Aplica el tamaño de letra y la cuadrícula comunes a los ejes."""
    ax.tick_params(axis="both", labelsize=fuente)
    ax.set_axisbelow(True)


# --------------------------------------------------------------------------
# Dibujo de cada panel
# --------------------------------------------------------------------------
def dibujar_envolvente(ax, puntos, envolvente, escalera, fuente, titulo):
    # Puntos de prueba, un color por resolucion
    """Dibuja los puntos de prueba, la envolvente convexa y los escalones elegidos."""
    for alto in RESOLUCIONES:
        xy = [(b, v) for b, v, h in puntos if h == alto]
        if xy:
            x, y = zip(*xy)
            ax.scatter(x, y, color=COLORES[alto], s=50, label=f"{alto}p", zorder=3)

    # Envolvente convexa
    hx, hy = zip(*envolvente)
    ax.plot(hx, hy, color="black", linewidth=2.5, zorder=2, label="Envolvente convexa")

    # Escalones elegidos, resaltados con un aro sobre la envolvente
    if escalera:
        ex = [e["bitrate"] for e in escalera]
        ey = [e["vmaf"] for e in escalera]
        ax.scatter(ex, ey, facecolors="none", edgecolors="black", linewidths=2.2,
                   s=260, zorder=5, label="Escalón de la escalera")

    if titulo:
        ax.set_title(titulo, fontsize=fuente + 2)
    ax.set_xlabel("Bitrate (kbps)", fontsize=fuente)
    ax.set_ylabel("VMAF", fontsize=fuente)
    ax.xaxis.set_major_locator(MaxNLocator(nbins=10, steps=[1, 2, 5, 10]))
    ax.xaxis.set_minor_locator(AutoMinorLocator(5))
    ax.yaxis.set_minor_locator(AutoMinorLocator(5))
    ax.grid(which="major", color="gray", alpha=0.6)
    ax.grid(which="minor", color="gray", alpha=0.2)
    ax.legend(loc="lower right", fontsize=fuente - 3, framealpha=0.95)
    estilo_ejes(ax, fuente)


def dibujar_escalera(ax, escalera, fuente, titulo):
    # El escalon de mayor calidad queda arriba.
    """Dibuja la escalera final, un escalón por barra, con su bitrate, VMAF y CRF."""
    n = len(escalera)
    bitrate_max = max(e["bitrate"] for e in escalera)

    for pos, e in enumerate(escalera):
        alto = alto_de(e["resolucion"])
        ax.barh(pos, e["bitrate"], height=0.68, color=COLORES.get(alto, "gray"),
                edgecolor="black", linewidth=0.6, zorder=3)
        etiqueta = (f"{e['bitrate']:.0f} kbps  |  VMAF {coma(e['vmaf'])}  |  CRF {e['crf']}")
        ax.text(e["bitrate"] + bitrate_max * 0.015, pos, etiqueta,
                va="center", ha="left", fontsize=fuente - 3)

    ax.set_yticks(range(n))
    ax.set_yticklabels([e["resolucion"] for e in escalera], fontsize=fuente)
    ax.set_xlim(0, bitrate_max * 1.75)  # espacio para las etiquetas
    ax.set_ylim(-0.6, n - 0.4)
    ax.xaxis.set_major_locator(MaxNLocator(nbins=8, steps=[1, 2, 5, 10]))
    ax.set_xlabel("Bitrate (kbps)", fontsize=fuente)
    ax.set_ylabel("Resolución", fontsize=fuente)
    ax.grid(axis="x", which="major", color="gray", alpha=0.5, zorder=0)
    if titulo:
        ax.set_title(titulo, fontsize=fuente + 2)
    estilo_ejes(ax, fuente)


def rotular_literal(ax, letra, fuente):
    """Pone 'a)' o 'b)' en la esquina superior izquierda del panel."""
    ax.text(-0.02, 1.04, letra, transform=ax.transAxes, fontsize=fuente + 4,
            fontweight="bold", va="bottom", ha="right")


# --------------------------------------------------------------------------
# Programa principal
# --------------------------------------------------------------------------
def main():
    # Las rutas se resuelven desde la carpeta donde esta este script.
    """Genera las figuras de la envolvente, de la escalera y la figura compuesta."""
    carpeta_script = Path(__file__).resolve().parent
    ruta_analisis = carpeta_script / ARCHIVO_ANALISIS
    ruta_escalera = carpeta_script / ARCHIVO_ESCALERA

    video = NOMBRE_VIDEO
    salida = carpeta_script / CARPETA_SALIDA
    salida.mkdir(parents=True, exist_ok=True)
    titulo = video if MOSTRAR_TITULO else None

    puntos, envolvente = cargar_analisis(ruta_analisis)
    escalera = cargar_escalera(ruta_escalera)
    escalones_sobre_curva = escalera if RESALTAR_ESCALONES else None
    f = TAMANO_FUENTE

    # a) Envolvente convexa
    fig, ax = plt.subplots(figsize=(12, 7))
    dibujar_envolvente(ax, puntos, envolvente, escalones_sobre_curva, f, titulo)
    fig.tight_layout()
    ruta_a = salida / f"{video}_envolvente_convexa.png"
    fig.savefig(ruta_a, dpi=DPI, bbox_inches="tight")
    plt.close(fig)

    # b) Escalera
    fig, ax = plt.subplots(figsize=(12, 6))
    dibujar_escalera(ax, escalera, f, titulo)
    fig.tight_layout()
    ruta_b = salida / f"{video}_escalera_bitrate.png"
    fig.savefig(ruta_b, dpi=DPI, bbox_inches="tight")
    plt.close(fig)

    generadas = [ruta_a, ruta_b]

    # Figura compuesta con a) y b)
    if GENERAR_COMBINADA:
        fig, (ax1, ax2) = plt.subplots(2, 1, figsize=(12, 14),
                                       gridspec_kw={"height_ratios": [1.15, 1]})
        dibujar_envolvente(ax1, puntos, envolvente, escalones_sobre_curva, f, None)
        dibujar_escalera(ax2, escalera, f, None)
        rotular_literal(ax1, "a)", f)
        rotular_literal(ax2, "b)", f)
        fig.tight_layout(h_pad=3)
        ruta_c = salida / f"{video}_ejemplo_escalera.png"
        fig.savefig(ruta_c, dpi=DPI, bbox_inches="tight")
        plt.close(fig)
        generadas.append(ruta_c)

    print("Figuras generadas")
    for ruta in generadas:
        print(f"  {ruta}")


if __name__ == "__main__":
    main()