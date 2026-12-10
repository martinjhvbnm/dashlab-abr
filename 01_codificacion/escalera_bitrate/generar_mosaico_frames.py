"""
generar_mosaico_frames.py
=========================

Extrae el mismo frame de cada video de la escalera de bitrate y arma mosaicos
para comparar visualmente las resoluciones en el informe.

Para cada instante candidato se generan dos imagenes:

  <video>_mosaico_t<seg>s.png        Mosaico con el frame completo de cada
                                     escalon. Una zona del cuadro queda
                                     marcada con un rectangulo punteado.
  <video>_mosaico_zoom_t<seg>s.png   Mosaico con un acercamiento de esa zona,
                                     sin suavizar, para que se aprecie la
                                     perdida de detalle en las resoluciones
                                     bajas.

Cada panel lleva como titulo el nombre del video, el numero de escalon, la
resolucion, el codec y el bitrate, datos que se leen del nombre del archivo
(por ejemplo BarScene_rung03_480p_libx264_656k.mp4). Los escalones se ordenan
de menor a mayor calidad, de izquierda a derecha y de arriba hacia abajo.

Como no se sabe de antemano que frame se ve mejor, el script genera varios
instantes candidatos (por defecto al 10, 25, 50, 75 y 90 % de la duracion).
Se revisan las imagenes de la carpeta de salida y se conserva la preferida.

Ubicacion
---------
Guardar este script en la carpeta "Tesis", junto a la carpeta "delivery" (donde
estan los videos y el manifest.json) y junto al script de las figuras de la
escalera:

    Tesis/
        delivery/                 videos de la escalera y manifest.json
        figuras/                  carpeta de salida (se crea si no existe)
        generar_mosaico_frames.py

Configuracion
-------------
El script no recibe argumentos por linea de comandos. Todos los parametros se
modifican en el bloque CONFIGURACION, al inicio del codigo:

  NOMBRE_VIDEO              Nombre que se usa en los archivos de salida.
  CARPETA_VIDEOS            Carpeta con los videos, relativa a este script.
  CARPETA_SALIDA            Carpeta donde se guardan los mosaicos.
  MOMENTOS_PORCENTAJE       Instantes candidatos como fraccion de la duracion.
  MOMENTOS_SEGUNDOS         Instantes candidatos en segundos. Si no esta vacia,
                            tiene prioridad sobre MOMENTOS_PORCENTAJE.
  COLUMNAS                  Numero de columnas del mosaico (las filas se
                            calculan solas).
  ZONA_ZOOM                 Zona del acercamiento como (x0, y0, x1, y1) en
                            fracciones del cuadro, con el origen arriba a la
                            izquierda. Ejemplo: (0.30, 0.50, 0.60, 0.80).
  MARCAR_ZONA               Dibuja el rectangulo de la zona en el mosaico
                            completo.
  TAMANO_FUENTE, DPI        Tamano de letra y resolucion de las imagenes.

Ejecucion
---------
Requiere Python 3, matplotlib y FFmpeg (incluye ffprobe) accesible desde el
PATH. Para comprobarlo, en una terminal: ffmpeg -version

Una vez ajustada la configuracion:

    python generar_mosaico_frames.py
"""

import math
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import matplotlib

matplotlib.use("Agg")  # no abre ventanas, solo guarda archivos
import matplotlib.pyplot as plt
from matplotlib.patches import Rectangle


# --------------------------------------------------------------------------
# CONFIGURACION: modifica estos valores para cada video.
# --------------------------------------------------------------------------
NOMBRE_VIDEO = "BarScene"            # Nombre para los archivos de salida
CARPETA_VIDEOS = "delivery"          # Carpeta con los videos de la escalera
CARPETA_SALIDA = "figuras/mosaicos"

MOMENTOS_PORCENTAJE = (0.10, 0.25, 0.50, 0.75, 0.90)
MOMENTOS_SEGUNDOS = ()               # Ejemplo: (5, 12.5, 30). Tiene prioridad.

COLUMNAS = 3
ZONA_ZOOM = (0.30, 0.50, 0.60, 0.80)  # (x0, y0, x1, y1) en fracciones del cuadro
MARCAR_ZONA = True

TAMANO_FUENTE = 13
DPI = 200

EXTENSIONES = (".mp4", ".mkv", ".mov", ".webm", ".ts")

# Nombre esperado: <video>_rung<N>_<alto>p_<codec>_<bitrate>k
PATRON_NOMBRE = re.compile(
    r"^(?P<video>.+)_rung(?P<n>\d+)_(?P<alto>\d+)p_(?P<codec>[^_]+)_(?P<kbps>\d+)k$"
)


# --------------------------------------------------------------------------
# FFmpeg
# --------------------------------------------------------------------------
def comprobar_ffmpeg():
    """Termina con un mensaje claro si ffmpeg o ffprobe no estan en el PATH."""
    for programa in ("ffmpeg", "ffprobe"):
        if shutil.which(programa) is None:
            sys.exit(
                f"No se encontro '{programa}' en el PATH. "
                "Instala FFmpeg o agregalo al PATH y vuelve a intentarlo."
            )


def duracion_video(ruta):
    """Devuelve la duracion del video en segundos, usando ffprobe."""
    comando = [
        "ffprobe", "-v", "error",
        "-show_entries", "format=duration",
        "-of", "default=noprint_wrappers=1:nokey=1",
        str(ruta),
    ]
    try:
        resultado = subprocess.run(comando, capture_output=True, text=True, check=True)
        return float(resultado.stdout.strip())
    except (subprocess.CalledProcessError, ValueError) as err:
        sys.exit(f"No pude leer la duracion de {ruta.name}: {err}")


def extraer_frame(ruta_video, segundo, ruta_png):
    """Guarda en ruta_png el frame de ruta_video que corresponde a 'segundo'."""
    comando = [
        "ffmpeg", "-v", "error", "-y",
        "-ss", f"{segundo:.3f}",
        "-i", str(ruta_video),
        "-frames:v", "1",
        str(ruta_png),
    ]
    try:
        subprocess.run(comando, capture_output=True, text=True, check=True)
    except subprocess.CalledProcessError as err:
        sys.exit(f"FFmpeg fallo con {ruta_video.name} en t={segundo:.2f} s:\n{err.stderr}")


# --------------------------------------------------------------------------
# Lectura de videos y titulos
# --------------------------------------------------------------------------
def buscar_videos(carpeta):
    """Devuelve los videos de la carpeta ordenados por nombre (escalon 1, 2, ...)."""
    if not carpeta.is_dir():
        sys.exit(f"No se encontro la carpeta de videos: {carpeta}")
    videos = sorted(
        p for p in carpeta.iterdir() if p.suffix.lower() in EXTENSIONES
    )
    if not videos:
        sys.exit(f"No hay videos ({', '.join(EXTENSIONES)}) en: {carpeta}")
    return videos


def titulo_de(ruta_video):
    """Arma el titulo de un panel a partir del nombre del archivo."""
    m = PATRON_NOMBRE.match(ruta_video.stem)
    if not m:
        return ruta_video.stem  # nombre inesperado: se usa tal cual
    return (
        f"{m['video']} escalón {int(m['n'])}\n"
        f"{m['alto']}p · {m['codec']} · {m['kbps']} kbps"
    )


def calcular_momentos(duracion):
    """Devuelve los instantes (en segundos) en los que se extraen los frames."""
    if MOMENTOS_SEGUNDOS:
        momentos = [t for t in MOMENTOS_SEGUNDOS if 0 <= t < duracion]
        if not momentos:
            sys.exit(f"Ningun instante de MOMENTOS_SEGUNDOS cae dentro de {duracion:.1f} s.")
        return momentos
    return [duracion * p for p in MOMENTOS_PORCENTAJE]


def validar_zona(zona):
    """Comprueba que la zona del acercamiento sea valida."""
    x0, y0, x1, y1 = zona
    if not (0 <= x0 < x1 <= 1 and 0 <= y0 < y1 <= 1):
        sys.exit("ZONA_ZOOM debe cumplir 0 <= x0 < x1 <= 1 y 0 <= y0 < y1 <= 1.")


# --------------------------------------------------------------------------
# Dibujo del mosaico
# --------------------------------------------------------------------------
def crear_mosaico(imagenes, titulos, suptitulo, recortar):
    """
    Dibuja un mosaico con una imagen por panel.

    Todas las imagenes se colocan en coordenadas normalizadas (0 a 1), de modo
    que cada panel muestra el mismo encuadre aunque las resoluciones difieran.
    Si recortar es True se muestra solo ZONA_ZOOM, con interpolacion "nearest"
    para que se vean los pixeles reales; si es False se muestra el cuadro
    completo con interpolacion suave, como lo veria un reproductor.
    """
    x0, y0, x1, y1 = ZONA_ZOOM
    n = len(imagenes)
    filas = math.ceil(n / COLUMNAS)

    # Se toma como referencia el frame de mayor resolucion para fijar proporciones.
    alto_ref, ancho_ref = max(imagenes, key=lambda im: im.shape[1]).shape[:2]
    if recortar:
        aspecto = ((y1 - y0) * alto_ref) / ((x1 - x0) * ancho_ref)
        interpolacion = "nearest"
    else:
        aspecto = alto_ref / ancho_ref
        interpolacion = "bilinear"

    ancho_celda = 6  # pulgadas
    fig, axes = plt.subplots(
        filas, COLUMNAS, squeeze=False, constrained_layout=True,
        figsize=(ancho_celda * COLUMNAS, (ancho_celda * aspecto + 0.9) * filas + 0.8),
    )

    for ax, img, titulo in zip(axes.flat, imagenes, titulos):
        ax.imshow(img, extent=(0, 1, 1, 0), interpolation=interpolacion, aspect="auto")
        ax.set_box_aspect(aspecto)
        if recortar:
            ax.set_xlim(x0, x1)
            ax.set_ylim(y1, y0)
        else:
            ax.set_xlim(0, 1)
            ax.set_ylim(1, 0)
            if MARCAR_ZONA:
                ax.add_patch(Rectangle((x0, y0), x1 - x0, y1 - y0, fill=False,
                                       edgecolor="yellow", linewidth=1.6,
                                       linestyle="--"))
        ax.set_title(titulo, fontsize=TAMANO_FUENTE)
        ax.set_xticks([])
        ax.set_yticks([])

    # Si sobran celdas en la ultima fila, se ocultan.
    for ax in list(axes.flat)[n:]:
        ax.set_visible(False)

    fig.suptitle(suptitulo, fontsize=TAMANO_FUENTE + 3, fontweight="bold")
    return fig


# --------------------------------------------------------------------------
# Programa principal
# --------------------------------------------------------------------------
def main():
    """Extrae los cuadros de cada instante candidato y guarda los mosaicos completo y ampliado."""
    comprobar_ffmpeg()
    validar_zona(ZONA_ZOOM)

    # Las rutas se resuelven desde la carpeta donde esta este script.
    carpeta_script = Path(__file__).resolve().parent
    videos = buscar_videos(carpeta_script / CARPETA_VIDEOS)
    salida = carpeta_script / CARPETA_SALIDA
    salida.mkdir(parents=True, exist_ok=True)

    # Se usa la duracion del video mas corto para que el instante exista en todos.
    duracion = min(duracion_video(v) for v in videos)
    momentos = calcular_momentos(duracion)
    titulos = [titulo_de(v) for v in videos]

    print(f"{len(videos)} videos encontrados, duracion {duracion:.1f} s")
    generadas = []

    with tempfile.TemporaryDirectory() as tmp:
        for t in momentos:
            # Mismo instante en todos los videos
            imagenes = []
            for i, video in enumerate(videos):
                ruta_png = Path(tmp) / f"frame_{i}_{t:.3f}.png"
                extraer_frame(video, t, ruta_png)
                imagenes.append(plt.imread(ruta_png))

            etiqueta = f"t{int(round(t)):03d}s"
            suptitulo = f"{NOMBRE_VIDEO} · frame en t = {t:.1f} s"

            # Mosaico completo
            fig = crear_mosaico(imagenes, titulos, suptitulo, recortar=False)
            ruta = salida / f"{NOMBRE_VIDEO}_mosaico_{etiqueta}.png"
            fig.savefig(ruta, dpi=DPI, bbox_inches="tight")
            plt.close(fig)
            generadas.append(ruta)

            # Mosaico con acercamiento
            fig = crear_mosaico(imagenes, titulos,
                                f"{suptitulo} (acercamiento)", recortar=True)
            ruta = salida / f"{NOMBRE_VIDEO}_mosaico_zoom_{etiqueta}.png"
            fig.savefig(ruta, dpi=DPI, bbox_inches="tight")
            plt.close(fig)
            generadas.append(ruta)

    print("Figuras generadas")
    for ruta in generadas:
        print(f"  {ruta}")


if __name__ == "__main__":
    main()
