#!/usr/bin/env python3
"""
evaluacion_objetiva.py
======================

Calcula el MOS con ITU-T P.1203 (modo 0) y las métricas complementarias (bitrate,
interrupciones, cambios de calidad y retardo inicial) de los JSON exportados por DASHLab,
y genera las tablas y gráficas por traza, video y algoritmo.

Uso
---
    python evaluacion_objetiva.py experimentos -o resultados
    python evaluacion_objetiva.py experimentos_contenido -o resultados_contenido --videos <carpeta_mpd>

Las pruebas que no llegaron al final se marcan como incompletas y se excluyen de las
medias (--incluir-incompletas para incluirlas). La escalera de calidades se toma del MPD.
"""
import argparse
import json
import re
import sys
import xml.etree.ElementTree as ET
from collections import Counter
from pathlib import Path
from urllib.parse import urlparse
from urllib.request import urlopen

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import seaborn as sns

try:
    from itu_p1203 import P1203Standalone
except ImportError:  # permite revisar el resto del análisis sin el paquete
    P1203Standalone = None

ORDEN_BASE = ["BOLA", "Throughput", "Pensieve", "Comyco"]
COLORES = {"BOLA": "#6c4cf5", "Throughput": "#1f8fd6", "Pensieve": "#d6479a", "Comyco": "#12a67c"}
# Tipo de contenido de cada video (para el resumen por tipo)
TIPOS = {"noticiass_60s": "En vivo", "deportes_60s": "En vivo", "sports_60s": "En vivo",
         "ducks_60s": "Almacenado", "animation_3dbf_40s_60s": "Almacenado", "sintel": "Almacenado"}
RE_CAMBIO = re.compile(r"Calidad\s+(\d+)\s*→\s*(\d+)")


# --------------------------------------------------------------------------
# Lectura de datos
# --------------------------------------------------------------------------
def cargar(ruta):
    """Lee el JSON de una sesión; devuelve None si no se puede leer."""
    try:
        d = json.loads(ruta.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(d, dict) or not d.get("samples") or "events" not in d:
        return None
    return d


def nombre_algoritmo(d):
    """Normaliza el nombre del algoritmo registrado en el JSON."""
    x = str(d.get("abr") or "?").lower()
    for clave, nombre in (("bola", "BOLA"), ("throughput", "Throughput"),
                          ("pensieve", "Pensieve"), ("comyco", "Comyco")):
        if clave in x:
            return nombre
    if "fixed" in x:
        return "Sin ABR"
    return str(d.get("abr") or "?")


def _local(tag):
    """Quita el espacio de nombres XML de una etiqueta."""
    return tag.rsplit("}", 1)[-1]


def _fps(txt):
    """Convierte una tasa de cuadros del MPD (p. ej. 30000/1001) a número."""
    try:
        if txt and "/" in txt:
            n, m = txt.split("/")
            return float(n) / float(m)
        return float(txt) if txt else None
    except (ValueError, ZeroDivisionError):
        return None


def _iso(txt):
    """Convierte una duración ISO 8601 del MPD a segundos."""
    m = re.fullmatch(r"P(?:\d+D)?T(?:(\d+(?:\.\d+)?)H)?(?:(\d+(?:\.\d+)?)M)?(?:(\d+(?:\.\d+)?)S)?", txt or "")
    if not m:
        return None
    h, mi, sg = (float(x) if x else 0.0 for x in m.groups())
    return h * 3600 + mi * 60 + sg


def parsear_mpd(texto):
    """Extrae del MPD la duración, la duración de segmento y las calidades."""
    raiz = ET.fromstring(texto)
    reps, segs, seg_dur = [], [], None
    for aset in (e for e in raiz.iter() if _local(e.tag) == "AdaptationSet"):
        representaciones = [e for e in aset.iter() if _local(e.tag) == "Representation"]
        es_video = (aset.get("contentType") == "video" or str(aset.get("mimeType", "")).startswith("video")
                    or any(r.get("width") for r in representaciones))
        if not es_video:
            continue
        for r in representaciones:
            if r.get("bandwidth"):
                reps.append({"kbps": float(r.get("bandwidth")) / 1000,
                             "res": f"{r.get('width')}x{r.get('height')}" if r.get("width") else None,
                             "fps": _fps(r.get("frameRate") or aset.get("frameRate") or aset.get("maxFrameRate"))})
        plantilla = next((e for e in aset.iter() if _local(e.tag) == "SegmentTemplate"), None)
        if plantilla is not None and not segs and seg_dur is None:
            esc = float(plantilla.get("timescale", 1))
            linea = next((e for e in plantilla.iter() if _local(e.tag) == "SegmentTimeline"), None)
            if linea is not None:
                for sg in (e for e in linea if _local(e.tag) == "S"):
                    segs += [float(sg.get("d")) / esc] * (max(int(sg.get("r", 0)), 0) + 1)
            elif plantilla.get("duration"):
                seg_dur = float(plantilla.get("duration")) / esc
    reps.sort(key=lambda r: r["kbps"])  # mismo orden que los índices de dash.js
    return {"reps": reps, "segs": segs, "seg_dur": seg_dur, "dur": _iso(raiz.get("mediaPresentationDuration"))}


def leer_mpd(mpd, ctx):
    """Obtiene el MPD de un video desde la carpeta local o el servidor."""
    if not mpd:
        return None
    if mpd.startswith("http"):
        try:
            with urlopen(mpd, timeout=5) as r:
                return r.read().decode("utf-8")
        except Exception:
            mpd = urlparse(mpd).path
    rel = Path(mpd.lstrip("/\\"))
    bases = [ctx["videos"], ctx["base"], ctx["script"], Path.cwd(), ctx["ruta"].parent, ctx["ruta"].parent.parent]
    for b in [x for x in bases if x]:
        for c in (Path(b) / rel, Path(b) / "dashlab" / rel,
                  Path(b) / Path(*rel.parts[1:]) if len(rel.parts) > 1 else None):
            if c and c.is_file():
                return c.read_text(encoding="utf-8")
    if ctx.get("servidor"):
        try:
            with urlopen(ctx["servidor"].rstrip("/") + "/" + str(rel).replace("\\", "/"), timeout=5) as r:
                return r.read().decode("utf-8")
        except Exception:
            pass
    return None


def info_video(d, ctx, a):
    """Devuelve los datos del MPD de un video, con caché."""
    clave = d.get("mpd") or d.get("video_id")
    if clave in ctx["cache"]:
        return ctx["cache"][clave]
    try:
        txt = leer_mpd(d.get("mpd"), ctx)
        mpd = parsear_mpd(txt) if txt else None
    except Exception:
        mpd = None
    if mpd is None:
        print(f"   ! No se encontró el MPD de '{clave}': se deduce la escalera de las muestras "
              f"(usa --videos o --servidor para indicarlo)")
    mpd = mpd or {}
    info = {"reps": mpd.get("reps", []),
            "segs": [] if a.seg_dur else mpd.get("segs", []),
            "seg_dur": a.seg_dur or mpd.get("seg_dur") or (None if mpd.get("segs") else 4.0),
            "dur_real": mpd.get("dur")}
    ctx["cache"][clave] = info
    return info


# --------------------------------------------------------------------------
# Análisis de un experimento
# --------------------------------------------------------------------------
def escalera(info, muestras):
    """Devuelve {nivel: (kbps, resolución, fps)}; prioriza el MPD."""
    if info["reps"]:
        return {i: (r["kbps"], r["res"] or "", r["fps"]) for i, r in enumerate(info["reps"])}
    por_nivel = {}
    for s in muestras:
        if s["bitrate_kbps"] and s["resolution"]:
            por_nivel.setdefault(int(s["quality_index"]), []).append((s["bitrate_kbps"], s["resolution"]))
    return {q: (*Counter(v).most_common(1)[0][0], None) for q, v in por_nivel.items()}


def calidad_reproducida(eventos, muestras):
    """Nivel mostrado en pantalla en cada instante (eventos 'Calidad a → b')."""
    cambios = sorted((e["video_time_s"], int(m.group(1)), int(m.group(2)))
                     for e in eventos if (m := RE_CAMBIO.search(e["event"])))
    q0 = cambios[0][1] if cambios else Counter(int(s["quality_index"]) for s in muestras).most_common(1)[0][0]

    def q_en(t):
        """Nivel mostrado en el instante t."""
        q = q0
        for tc, _, nuevo in cambios:
            if tc <= t:
                q = nuevo
            else:
                break
        return q
    return q_en


def limites_segmentos(info, dur):
    """Devuelve el inicio y la duración de cada segmento del video."""
    ini, i = 0.0, 0
    while ini < dur - 0.05:
        paso = info["segs"][min(i, len(info["segs"]) - 1)] if info["segs"] else info["seg_dur"]
        yield ini, min(paso, dur - ini)
        ini += paso
        i += 1


def interrupciones(eventos, t_fin):
    """Lista [posición en el video (s), duración (s)] de cada interrupción."""
    lista, inicio = [], None
    for e in eventos:
        if "Interrupci" in e["event"]:
            inicio = (e["t_s"], e["video_time_s"])
        elif "Reproducci" in e["event"] and "recuperada" in e["event"] and inicio:
            lista.append([inicio[1], max(0.0, e["t_s"] - inicio[0])])
            inicio = None
    if inicio:
        lista.append([inicio[1], max(0.0, t_fin - inicio[0])])
    return lista


def calcular_mos(segs, stalls, a):
    """Calcula el MOS con P.1203 a partir de los segmentos y las interrupciones."""
    if P1203Standalone is None:
        return {"mos_final": np.nan, "mos_sin_interrupciones": np.nan, "mos_interrupciones": np.nan}, None
    entrada = {"I11": {"segments": [], "streamId": 1},
               "I13": {"segments": segs, "streamId": 1},
               "I23": {"stalling": stalls, "streamId": 1},
               "IGen": {"displaySize": a.pantalla, "device": a.dispositivo, "viewingDistance": 0}}
    try:
        r = P1203Standalone(entrada, quiet=True).calculate_complete()
        return {"mos_final": float(r["O46"]), "mos_sin_interrupciones": float(r["O35"]),
                "mos_interrupciones": float(r["O23"])}, entrada
    except Exception as exc:
        print(f"   ! P.1203 falló: {exc}")
        return {"mos_final": np.nan, "mos_sin_interrupciones": np.nan, "mos_interrupciones": np.nan}, entrada


def analizar(d, a, ctx):
    """Obtiene las métricas y la entrada de P.1203 de una sesión."""
    ev, sm = d["events"], d["samples"]
    info = info_video(d, ctx, a)
    lad = escalera(info, sm)
    if not lad:
        raise ValueError("no hay niveles de calidad válidos")

    def nivel(q):
        """Datos del nivel q, o del más cercano si no está en la escalera."""
        return lad[q] if q in lad else lad[min(lad, key=lambda k: abs(k - q))]

    fin = [e for e in ev if "Fin del experimento" in e["event"]]
    completo = bool(fin)
    dur_vista = fin[-1]["video_time_s"] if fin else max(s["video_time_s"] for s in sm)
    t_fin = max([e["t_s"] for e in ev] + [s["t_s"] for s in sm])

    # Segmentos realmente reproducidos (sólo hasta donde llegó el video)
    q_en = calidad_reproducida(ev, sm)
    segs, qs = [], []
    for ini, du in limites_segmentos(info, dur_vista):
        q = q_en(ini + du / 2)
        kbps, res, fps = nivel(q)
        qs.append(q)
        segs.append({"bitrate": float(kbps), "codec": "h264", "duration": round(du, 3),
                     "fps": float(a.fps or fps or 24.0), "resolution": res.replace("X", "x"),
                     "start": round(ini, 3)})
    if not segs:
        raise ValueError("no se reprodujo ningún segmento")

    br = np.array([s["bitrate"] for s in segs])
    du = np.array([s["duration"] for s in segs])
    saltos = [abs(br[i] - br[i - 1]) for i in range(1, len(br)) if qs[i] != qs[i - 1]]

    inter = interrupciones(ev, t_fin)
    t_int = sum(x[1] for x in inter)

    play = next((e["t_s"] for e in ev if "Reproducci" in e["event"] and "iniciada" in e["event"]), None)
    retardo = max(0.0, sm[0]["t_s"] - play) if play is not None else 0.0
    stall_p1203 = ([[0.0, round(retardo, 3)]] if (retardo > 0 and not a.sin_inicio) else []) + inter

    mos, entrada = calcular_mos(segs, stall_p1203, a)

    alg = nombre_algoritmo(d)
    q_fija = Counter(int(s["quality_index"]) for s in sm).most_common(1)[0][0] if alg == "Sin ABR" else ""
    video = d.get("video_id", "")
    fila = {"experimento": d.get("experiment_id", ""), "video": video,
            "tipo": TIPOS.get(video, ""),
            "algoritmo": alg, "q_fija": q_fija,
            "run": int(m.group(1)) if (m := re.search(r"run(\d+)", d.get("experiment_id", ""))) else np.nan,
            "traza": d.get("network_trace") or ctx["traza_defecto"],
            "completo": completo,
            "video_visto_s": round(dur_vista, 1),
            "duracion_total_s": round(info["dur_real"], 1) if info["dur_real"] else np.nan,
            "bitrate_prom_kbps": round(float(np.average(br, weights=du)), 1),
            "n_cambios_calidad": len(saltos),
            "amplitud_cambio_kbps": round(float(np.mean(saltos)), 1) if saltos else 0.0,
            "n_interrupciones": len(inter),
            "tiempo_interrupciones_s": round(t_int, 2),
            "ratio_rebuffering_pct": round(100 * t_int / (dur_vista + t_int), 2),
            "retardo_inicio_s": round(retardo, 2),
            "buffer_prom_s": round(float(np.mean([s["buffer_s"] for s in sm])), 2),
            **{k: round(v, 3) for k, v in mos.items()}}
    return fila, entrada


# --------------------------------------------------------------------------
# Gráficas
# --------------------------------------------------------------------------
def estilo():
    """Aplica el estilo común de las gráficas."""
    sns.set_theme(style="whitegrid", context="notebook", font_scale=1.0)
    plt.rcParams.update({"font.family": "sans-serif", "axes.spines.top": False, "axes.spines.right": False,
                         "axes.titleweight": "bold", "axes.titlesize": 12.5, "figure.facecolor": "white"})


def guardar(fig, carpeta, nombre):
    """Guarda una figura en PNG y PDF."""
    carpeta.mkdir(parents=True, exist_ok=True)
    fig.tight_layout()
    fig.savefig(carpeta / f"{nombre}.png", dpi=300, bbox_inches="tight")
    fig.savefig(carpeta / f"{nombre}.pdf", bbox_inches="tight")
    plt.close(fig)


def orden_y_paleta(df):
    """Devuelve el orden de los algoritmos y su color."""
    presentes = set(df["algoritmo"])
    orden = [o for o in ORDEN_BASE if o in presentes] + sorted(presentes - set(ORDEN_BASE))
    grises = iter(["#555555", "#8a8a8a", "#b0b0b0", "#3a3a3a"])
    pal = {o: COLORES.get(o) or next(grises, "#777777") for o in orden}
    return orden, pal


def fig_panel(df, carpeta, titulo_traza):
    """Panel de MOS, bitrate, interrupciones y cambios por algoritmo para una traza."""
    orden, pal = orden_y_paleta(df)
    n = df["algoritmo"].value_counts()
    etiquetas = [f"{o}\n(n={n.get(o, 0)})" for o in orden]
    cols = [("mos_final", "MOS estimado (ITU-T P.1203)", (1, 5)),
            ("bitrate_prom_kbps", "Bitrate promedio (kbps)", None),
            ("tiempo_interrupciones_s", "Tiempo en interrupciones (s)", None),
            ("n_cambios_calidad", "Cambios de calidad (n.º)", None)]
    fig, axs = plt.subplots(2, 2, figsize=(12, 8.5))
    for ax, (col, titulo, lim) in zip(axs.ravel(), cols):
        if df[col].notna().any():
            sns.barplot(data=df, x="algoritmo", y=col, order=orden, hue="algoritmo", palette=pal,
                        errorbar="sd", capsize=0.12, saturation=0.9, ax=ax, legend=False)
            sns.stripplot(data=df, x="algoritmo", y=col, order=orden, color="#1d1d2b",
                          size=3.6, alpha=0.5, jitter=0.18, ax=ax)
        else:
            ax.text(0.5, 0.5, "Sin datos", ha="center", va="center", transform=ax.transAxes)
        ax.set_title(titulo, loc="left")
        ax.set_xlabel("")
        ax.set_ylabel("")
        ax.set_xticks(range(len(orden)))
        ax.set_xticklabels(etiquetas)
        if lim:
            ax.set_ylim(*lim)
        else:
            ax.set_ylim(bottom=0)
    fig.suptitle(f"Evaluación objetiva por algoritmo ABR — {titulo_traza}\n"
                 f"(media ± desviación estándar; puntos = experimentos)",
                 x=0.01, ha="left", fontsize=13, fontweight="bold")
    guardar(fig, carpeta, "fig1_panel_metricas")


def fig_compromiso(df, carpeta, titulo_traza):
    """Gráfica de compromiso entre bitrate e interrupciones por algoritmo."""
    orden, pal = orden_y_paleta(df)
    fig, ax = plt.subplots(figsize=(8, 5.8))
    sns.scatterplot(data=df, x="bitrate_prom_kbps", y="tiempo_interrupciones_s", hue="algoritmo",
                    style="algoritmo", hue_order=orden, style_order=orden, palette=pal, s=75,
                    alpha=0.75, edgecolor="white", ax=ax)
    medias = df.groupby("algoritmo")[["bitrate_prom_kbps", "tiempo_interrupciones_s"]].mean()
    for alg, fila in medias.iterrows():
        ax.scatter(fila.iloc[0], fila.iloc[1], s=260, marker="X", color=pal[alg],
                   edgecolor="black", linewidth=1.2, zorder=5)
    ax.set_xlabel("Bitrate promedio (kbps)  → mayor calidad")
    ax.set_ylabel("Tiempo en interrupciones (s)  → peor fluidez")
    ax.set_ylim(bottom=0)
    ax.set_title(f"Compromiso calidad–fluidez — {titulo_traza}\n(X = media; mejor: abajo a la derecha)",
                 loc="left", fontsize=11.5)
    ax.legend(title="", frameon=False)
    guardar(fig, carpeta, "fig2_compromiso_calidad_fluidez")


def fig_videos(df, carpeta, traza):
    """Compara los videos en una traza: MOS, bitrate e interrupciones por video y algoritmo (IC 95 %)."""
    orden, pal = orden_y_paleta(df)
    videos = sorted(df["video"].unique(), key=lambda v: (TIPOS.get(v, "~"), v))
    etiquetas = [f"{v}\n({TIPOS[v]})" if TIPOS.get(v) else v for v in videos]
    cols = [("mos_final", "MOS estimado (ITU-T P.1203)", (1, 5)),
            ("bitrate_prom_kbps", "Bitrate promedio (kbps)", None),
            ("tiempo_interrupciones_s", "Tiempo en interrupciones (s)", None)]
    fig, axs = plt.subplots(3, 1, figsize=(12, 13))
    for ax, (col, titulo, lim) in zip(axs, cols):
        sns.barplot(data=df, x="video", y=col, order=videos, hue="algoritmo", hue_order=orden,
                    palette=pal, errorbar=("ci", 95), capsize=0.05, saturation=0.9, ax=ax)
        ax.set_title(titulo, loc="left")
        ax.set_xlabel(""); ax.set_ylabel("")
        ax.set_xticks(range(len(videos))); ax.set_xticklabels(etiquetas)
        ax.set_ylim(*lim) if lim else ax.set_ylim(bottom=0)
        manejadores, nombres = ax.get_legend_handles_labels()
        ax.get_legend().remove()
    fig.legend(manejadores, nombres, loc="upper right", ncol=len(orden), frameon=False, fontsize=10)
    fig.suptitle(f"Comparación entre videos — {traza}\n(media ± intervalo de confianza al 95 %)",
                 x=0.01, ha="left", fontsize=13, fontweight="bold")
    guardar(fig, carpeta, f"fig3_comparacion_videos_{traza}")


# --------------------------------------------------------------------------
def main():
    """Procesa todos los JSON, guarda las tablas y genera las gráficas."""
    ap = argparse.ArgumentParser(description="Evaluación objetiva de experimentos DASHLab")
    ap.add_argument("carpeta", nargs="?", default=None, help="Carpeta con los JSON (se busca en subcarpetas)")
    ap.add_argument("-o", "--salida", default=None)
    ap.add_argument("--videos", default=None, help="Carpeta donde están los videos/MPD")
    ap.add_argument("--servidor", default=None, help="URL del servidor de videos, p. ej. http://10.10.10.1:8080")
    ap.add_argument("--seg-dur", type=float, default=None)
    ap.add_argument("--fps", type=float, default=None)
    ap.add_argument("--pantalla", default="1920x1080")
    ap.add_argument("--dispositivo", default="pc", choices=["pc", "handheld", "mobile"])
    ap.add_argument("--sin-inicio", action="store_true", help="No contar el retardo inicial como interrupción")
    ap.add_argument("--incluir-incompletas", action="store_true",
                    help="Incluir en medias y gráficas las pruebas que no terminaron el video")
    ap.add_argument("--sep", default=",")
    ap.add_argument("--solo-videos", nargs="+", default=None,
                    help="Analizar sólo estos video_id (p. ej. los 4 de la campaña de contenidos)")
    a = ap.parse_args()

    if P1203Standalone is None:
        print("AVISO: no está instalado itu_p1203 (pip install itu-p1203); el MOS saldrá vacío.\n")

    script = Path(__file__).resolve().parent
    base = Path(a.carpeta).resolve() if a.carpeta else script
    salida = Path(a.salida).resolve() if a.salida else base / "resultados_objetivos"
    entradas = salida / "p1203_entradas"
    entradas.mkdir(parents=True, exist_ok=True)
    fijo = {"base": base, "script": script, "videos": Path(a.videos) if a.videos else None,
            "servidor": a.servidor, "cache": {}}

    archivos = [r for r in sorted(base.rglob("*.json")) if salida not in r.resolve().parents]
    filas = []
    for ruta in archivos:
        d = cargar(ruta)
        if d is None:
            continue
        if a.solo_videos and d.get("video_id") not in a.solo_videos:
            continue
        ctx = {**fijo, "ruta": ruta,
               "traza_defecto": ruta.parent.name}
        try:
            fila, entrada = analizar(d, a, ctx)
        except Exception as exc:
            print(f"- {ruta.name}: omitido ({exc})")
            continue
        fila["archivo"] = ruta.name
        filas.append(fila)
        if entrada:
            (entradas / f"{ruta.stem}_p1203.json").write_text(json.dumps(entrada, indent=1), encoding="utf-8")
        estado = "" if fila["completo"] else f"  [INCOMPLETA: vio {fila['video_visto_s']:.0f} s]"
        print(f"- [{fila['video']} | {fila['traza']}] {ruta.name}: {fila['algoritmo']:<11} MOS {fila['mos_final']:.2f}  "
              f"bitrate {fila['bitrate_prom_kbps']:.0f} kbps  interrupciones {fila['n_interrupciones']} "
              f"({fila['tiempo_interrupciones_s']:.1f} s){estado}")

    if not filas:
        sys.exit("No se encontró ningún .json válido")

    todo = pd.DataFrame(filas)
    todo.to_csv(salida / "metricas_por_experimento.csv", index=False, sep=a.sep, encoding="utf-8-sig")

    df = todo if a.incluir_incompletas else todo[todo["completo"]]
    excluidas = len(todo) - len(df)
    if excluidas:
        print(f"\n{excluidas} prueba(s) incompleta(s) excluida(s) de medias y gráficas "
              f"(usa --incluir-incompletas para incluirlas).")
    if df.empty:
        sys.exit("No hay pruebas completas para resumir.")

    metricas = ["mos_final", "mos_sin_interrupciones", "mos_interrupciones", "bitrate_prom_kbps",
                "n_cambios_calidad", "amplitud_cambio_kbps", "n_interrupciones", "tiempo_interrupciones_s",
                "ratio_rebuffering_pct", "retardo_inicio_s", "buffer_prom_s"]
    def resumir(claves, nombre):
        """Guarda la tabla de medias y desviaciones agrupada por las claves indicadas."""
        r = df.groupby(claves)[metricas].agg(["mean", "std"]).round(3)
        r.columns = [f"{m}_{s}" for m, s in r.columns]
        r.insert(0, "n_experimentos", df.groupby(claves).size())
        r.reset_index().to_csv(salida / nombre, index=False, sep=a.sep, encoding="utf-8-sig")

    varios = df["video"].nunique() > 1
    resumir(["traza", "algoritmo"], "resumen_por_traza_y_algoritmo.csv")
    if varios:
        resumir(["video", "traza", "algoritmo"], "resumen_por_video_traza_y_algoritmo.csv")
        if (df["tipo"] != "").any():
            resumir(["tipo", "traza", "algoritmo"], "resumen_por_tipo_traza_y_algoritmo.csv")

    estilo()
    grupos = df.groupby(["video", "traza"]) if varios else df.groupby(["traza"])
    for clave, sub in grupos:
        video, traza = (clave if varios else ("", clave[0] if isinstance(clave, tuple) else clave))
        carpeta = salida / "figuras" / video / traza if varios else salida / "figuras" / traza
        titulo = f"{video} — {traza}" if varios else f"traza {traza}"
        fig_panel(sub, carpeta, titulo)
        fig_compromiso(sub, carpeta, titulo)
        orden, _ = orden_y_paleta(sub)
        tabla = (sub.groupby("algoritmo")[["mos_final", "bitrate_prom_kbps", "tiempo_interrupciones_s",
                                           "n_interrupciones", "n_cambios_calidad"]]
                 .mean().round(2).reindex(orden))
        tabla.insert(0, "n", sub.groupby("algoritmo").size().reindex(orden))
        print(f"\n=== {titulo} (media) ===")
        print(tabla.to_string())
    if varios:
        for traza, sub in df.groupby("traza"):
            fig_videos(sub, salida / "figuras" / "comparacion_videos", traza)

    print(f"\nListo. Resultados en: {salida}")


if __name__ == "__main__":
    main()