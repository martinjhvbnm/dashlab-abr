#!/usr/bin/env python3
"""
evaluacion_objetiva.py
======================

Calcula el MOS con ITU-T P.1203 (modo 0) y las métricas complementarias (bitrate,
interrupciones, cambios de calidad y retardo inicial) de los JSON exportados por DASHLab,
y genera las tablas y figuras por traza, video, tipo de contenido y algoritmo.

Uso
---
    python evaluacion_objetiva.py experimentos -o resultados --videos <carpeta_mpd>
    python evaluacion_objetiva.py --desde-csv resultados/metricas_por_experimento.csv

Las pruebas que no llegaron al final se marcan como incompletas y se excluyen de las
medias (--incluir-incompletas para incluirlas). La escalera de calidades se toma del MPD.
Con --desde-csv solo se rehacen las tablas y las figuras, sin recalcular el MOS.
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

ORDEN_BASE = ["BOLA", "Throughput", "Pensieve", "Comyco", "Sin ABR"]
COLORES = {"BOLA": "#1f5fa8", "Throughput": "#5aa0d8", "Pensieve": "#2e8b57", "Comyco": "#e08a1e",
           "Sin ABR": "#9e9e9e"}
# Tipo de contenido de cada video (para el resumen por tipo)
TIPOS = {"noticiass_60s": "En vivo", "deportes_60s": "En vivo", "sports_60s": "En vivo",
         "ducks_60s": "Almacenado", "animation_3dbf_40s_60s": "Almacenado", "entrevista_60s": "Almacenado",
         "sintel": "Almacenado"}
# Nombre de cada video en tablas y figuras
NOMBRES = {"ducks_60s": "Documental", "animation_3dbf_40s_60s": "Animación", "entrevista_60s": "Entrevista",
           "noticiass_60s": "Noticias", "deportes_60s": "Deportes", "sintel": "Sintel"}
# Etiqueta del eje x de las figuras
ETIQUETAS = {"ducks_60s": "Documental\n(patos)\nalmacenado", "animation_3dbf_40s_60s": "Animación\n(3D)\nalmacenado",
             "entrevista_60s": "Entrevista\n(conversación)\nalmacenado", "noticiass_60s": "Noticias\n(noticiero)\nen vivo",
             "deportes_60s": "Deportes\n(fútbol)\nen vivo", "sintel": "Sintel\n(animación)\nalmacenado"}
TRAZAS = {"traza_alta": "alta", "traza_media": "media", "traza_baja": "baja"}
CM = 1 / 2.54
ANCHO_CM = 15.5  # ancho de texto de la tesis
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

    # Segmentos reproducidos (solo hasta donde llegó el video)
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
    sns.set_theme(style="whitegrid", rc={
        "font.family": "sans-serif", "font.sans-serif": ["Arial", "Liberation Sans", "DejaVu Sans"],
        "font.size": 10, "axes.labelsize": 10, "xtick.labelsize": 10, "ytick.labelsize": 10,
        "legend.fontsize": 10, "axes.edgecolor": "#333333", "axes.linewidth": 0.8,
        "grid.color": "#dddddd", "figure.facecolor": "white"})


def guardar(fig, carpeta, nombre):
    """Guarda una figura en PNG a 300 dpi."""
    carpeta.mkdir(parents=True, exist_ok=True)
    fig.savefig(carpeta / f"{nombre}.png", dpi=300, facecolor="white")
    plt.close(fig)
    print(f"  figura: {carpeta / nombre}.png")


def orden_y_paleta(df):
    """Devuelve el orden de los algoritmos y su color."""
    presentes = set(df["algoritmo"])
    orden = [o for o in ORDEN_BASE if o in presentes] + sorted(presentes - set(ORDEN_BASE))
    grises = iter(["#555555", "#8a8a8a", "#b0b0b0", "#3a3a3a"])
    pal = {o: COLORES.get(o) or next(grises, "#777777") for o in orden}
    return orden, pal


def orden_videos(df):
    """Ordena los videos: primero los almacenados y luego los en vivo."""
    pos = {v: i for i, v in enumerate(NOMBRES)}
    return sorted(df["video"].unique(), key=lambda v: (TIPOS.get(v) != "Almacenado", pos.get(v, 99), v))


def _literal(ax, txt, dy):
    """Escribe el literal a), b), c) debajo de una gráfica."""
    ax.text(0.5, dy, txt, transform=ax.transAxes, ha="center", va="top", fontsize=10)


def _coma(ax, dec):
    """Usa coma decimal en el eje y."""
    from matplotlib.ticker import FuncFormatter
    ax.yaxis.set_major_formatter(FuncFormatter(lambda v, p: f"{v:.{dec}f}".replace(".", ",")))


def _leyenda(fig, orden, pal):
    """Leyenda común de los algoritmos en la parte superior."""
    h = [plt.Rectangle((0, 0), 1, 1, color=pal[a]) for a in orden]
    fig.legend(h, orden, loc="upper center", ncol=len(orden), frameon=False, bbox_to_anchor=(0.5, 1.0),
               handlelength=1.2, columnspacing=1.2)


def _ic95(x):
    """Intervalo de confianza del 95 % con t de Student."""
    from scipy import stats
    x = np.asarray(x, dtype=float); n = len(x); m = x.mean()
    if n < 2:
        return m, m
    h = stats.t.ppf(0.975, n - 1) * x.std(ddof=1) / np.sqrt(n)
    return m - h, m + h


def _barras(ax, df, col, videos, orden, pal):
    """Barras por video y algoritmo (media e IC 95 %) con el valor medio encima."""
    d = df.assign(video=pd.Categorical(df["video"], videos))
    sns.barplot(data=d, x="video", y=col, order=videos, hue="algoritmo", hue_order=orden, palette=pal,
                errorbar=_ic95, err_kws={"linewidth": 0.9}, capsize=0.1, saturation=1, ax=ax, legend=False)
    ax.set_xlabel("")
    fmt = {"mos_final": lambda m: f"{m:.2f}", "bitrate_prom_kbps": lambda m: f"{m:.0f}",
           "tiempo_interrupciones_s": lambda m: f"{m:.1f}"}.get(col, lambda m: f"{m:.2f}")
    g = d.groupby(["algoritmo", "video"], observed=True)[col].agg(["mean", "std", "count"])
    presentes = [o for o in orden if o in set(d["algoritmo"])]
    tope = 0.0
    for alg, cont in zip(presentes, ax.containers):
        for v, barra in zip(videos, cont):
            if (alg, v) not in g.index:
                continue
            m, sd, n = g.loc[(alg, v)]
            ic = _ic95(d.loc[(d["algoritmo"] == alg) & (d["video"] == v), col])[1] - m
            tope = max(tope, m + ic)
            ax.annotate(fmt(m).replace(".", ","), (barra.get_x() + barra.get_width() / 2, m + ic),
                        xytext=(0, 2), textcoords="offset points", rotation=90, ha="center", va="bottom",
                        fontsize=6.5, color="#222222")
    alm = [v for v in videos if TIPOS.get(v) == "Almacenado"]
    if 0 < len(alm) < len(videos):  # separa almacenados de en vivo
        ax.axvline(len(alm) - 0.5, color="#666666", lw=0.8, ls="--")
    return tope


def _ejes(ax, col, ymax_bitrate, tope=0.0):
    """Límites y marcas del eje y según la métrica."""
    if col == "mos_final":
        ax.set_ylim(1, 5.7); ax.set_yticks([1, 2, 3, 4, 5]); _coma(ax, 1)
    elif col == "tiempo_interrupciones_s":
        from matplotlib.ticker import MaxNLocator
        ax.set_ylim(0, max(1.0, tope) * 1.3)
        ax.yaxis.set_major_locator(MaxNLocator(nbins=5, steps=[1, 2, 2.5, 5, 10]))
        _coma(ax, 1 if tope < 2 else 0)
    else:
        from matplotlib.ticker import MultipleLocator
        ax.set_ylim(0, ymax_bitrate * 1.12); ax.set_yticks(np.arange(0, ymax_bitrate + 1, 1000)); _coma(ax, 0)


def _etiquetas_x(ax, videos, mostrar):
    """Nombres de los videos en el eje x."""
    ax.set_xticks(range(len(videos)))
    ax.set_xticklabels([ETIQUETAS.get(v, f"{NOMBRES.get(v, v)}\n{TIPOS.get(v, '').lower()}") for v in videos],
                       linespacing=1.1)
    ax.tick_params(axis="x", labelbottom=mostrar)


def fig_traza(df, carpeta, traza, ymax_bitrate):
    """Figura de una traza: a) MOS, b) bitrate medio y c) tiempo en interrupciones."""
    orden, pal = orden_y_paleta(df)
    videos = orden_videos(df)
    paneles = [("mos_final", "MOS"), ("bitrate_prom_kbps", "Bitrate medio (kbps)"),
               ("tiempo_interrupciones_s", "Tiempo en\ninterrupciones (s)")]
    fig, axs = plt.subplots(3, 1, figsize=(ANCHO_CM * CM, 21.5 * CM))
    for k, (ax, (col, lab)) in enumerate(zip(axs, paneles)):
        tope = _barras(ax, df, col, videos, orden, pal)
        ax.set_ylabel(lab)
        _ejes(ax, col, ymax_bitrate, tope)
        _etiquetas_x(ax, videos, True)
        _literal(ax, "abc"[k] + ")", -0.40)
    _leyenda(fig, orden, pal)
    fig.tight_layout(rect=(0, 0, 1, 0.975), h_pad=0.8)
    guardar(fig, carpeta, f"fig_{traza}")


def fig_metrica_trazas(df, carpeta, col, etiqueta, nombre, ymax_bitrate):
    """Una métrica en las tres trazas en una sola figura."""
    orden, pal = orden_y_paleta(df)
    videos = orden_videos(df)
    trazas = [t for t in TRAZAS if t in set(df["traza"])] + sorted(set(df["traza"]) - set(TRAZAS))
    fig, axs = plt.subplots(len(trazas), 1, figsize=(ANCHO_CM * CM, 7.2 * len(trazas) * CM), squeeze=False)
    for k, (ax, tr) in enumerate(zip(axs[:, 0], trazas)):
        tope = _barras(ax, df[df["traza"] == tr], col, videos, orden, pal)
        ax.set_ylabel(f"{etiqueta}\ntraza {TRAZAS.get(tr, tr)}")
        _ejes(ax, col, ymax_bitrate, tope)
        _etiquetas_x(ax, videos, True)
        _literal(ax, "abcdef"[k] + ")", -0.40)
    _leyenda(fig, orden, pal)
    fig.tight_layout(rect=(0, 0, 1, 1 - 0.55 / (7.2 * len(trazas))), h_pad=1.0)
    guardar(fig, carpeta, nombre)


def fig_tipo_contenido(df, carpeta):
    """MOS por tipo de contenido: a) almacenado y b) en vivo, en las tres trazas."""
    d = df.assign(tipo=df["video"].map(TIPOS))
    d = d[d["tipo"].isin(["Almacenado", "En vivo"])]
    if d["tipo"].nunique() < 2:
        return
    orden, pal = orden_y_paleta(d)
    trazas = [t for t in TRAZAS if t in set(d["traza"])]
    etiquetas = [f"Traza {TRAZAS[t]}" for t in trazas]
    fig, axs = plt.subplots(2, 1, figsize=(ANCHO_CM * CM, 15 * CM))
    for k, (ax, tipo) in enumerate(zip(axs, ["Almacenado", "En vivo"])):
        s = d[d["tipo"] == tipo].assign(traza=lambda x: pd.Categorical(x["traza"], trazas))
        sns.barplot(data=s, x="traza", y="mos_final", order=trazas, hue="algoritmo", hue_order=orden,
                    palette=pal, errorbar=_ic95, err_kws={"linewidth": 0.9}, capsize=0.1, saturation=1,
                    ax=ax, legend=False)
        g = s.groupby(["algoritmo", "traza"], observed=True)["mos_final"]
        for alg, cont in zip([o for o in orden if o in set(s["algoritmo"])], ax.containers):
            for tr, barra in zip(trazas, cont):
                x = s.loc[(s["algoritmo"] == alg) & (s["traza"] == tr), "mos_final"]
                if x.empty:
                    continue
                m = x.mean(); tope = _ic95(x)[1]
                ax.annotate(f"{m:.2f}".replace(".", ","), (barra.get_x() + barra.get_width() / 2, tope),
                            xytext=(0, 2), textcoords="offset points", rotation=90, ha="center", va="bottom",
                            fontsize=7, color="#222222")
        vids = [NOMBRES.get(v, v).lower() for v in orden_videos(s)]
        lista = vids[0] if len(vids) == 1 else ", ".join(vids[:-1]) + " y " + vids[-1]
        ax.set_title(f"Contenido {tipo.lower()}: promedio de {lista} ({s['video'].nunique()} videos)",
                     fontsize=10, pad=6, loc="left")
        ax.set_xlabel(""); ax.set_ylabel("MOS promedio")
        ax.set_ylim(1, 5.7); ax.set_yticks([1, 2, 3, 4, 5]); _coma(ax, 1)
        ax.set_xticks(range(len(trazas))); ax.set_xticklabels(etiquetas)
        _literal(ax, "ab"[k] + ")", -0.16)
    _leyenda(fig, orden, pal)
    fig.tight_layout(rect=(0, 0, 1, 0.955), h_pad=1.6)
    guardar(fig, carpeta, "fig_tipo_contenido")


def figuras(df, carpeta):
    """Genera todas las figuras en la carpeta indicada."""
    estilo()
    medias = df.groupby(["traza", "video", "algoritmo"])["bitrate_prom_kbps"].mean()
    ymax = float(np.ceil(medias.max() * 1.25 / 1000) * 1000)
    for traza, sub in df.groupby("traza"):
        fig_traza(sub, carpeta, traza, ymax)
    if df["traza"].nunique() > 1:
        fig_metrica_trazas(df, carpeta, "mos_final", "MOS", "fig_mos_tres_trazas", ymax)
        fig_metrica_trazas(df, carpeta, "bitrate_prom_kbps", "Bitrate (kbps)", "fig_bitrate_tres_trazas", ymax)
        fig_metrica_trazas(df, carpeta, "tiempo_interrupciones_s", "Interrup. (s)",
                           "fig_interrupciones_tres_trazas", ymax)
        fig_tipo_contenido(df, carpeta)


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
    ap.add_argument("--desde-csv", default=None,
                    help="Rehace solo tablas y figuras desde un metricas_por_experimento.csv")
    a = ap.parse_args()

    if a.desde_csv:
        todo = pd.read_csv(a.desde_csv, sep=a.sep, encoding="utf-8-sig")
        todo["tipo"] = todo["video"].map(TIPOS).fillna(todo.get("tipo", "")).fillna("")
        salida = Path(a.salida).resolve() if a.salida else Path(a.desde_csv).resolve().parent
        resumir_y_graficar(todo, salida, a)
        return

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
    resumir_y_graficar(todo, salida, a)


def resumir_y_graficar(todo, salida, a):
    """Guarda las tablas de resumen y genera las figuras."""
    salida.mkdir(parents=True, exist_ok=True)
    df = todo if a.incluir_incompletas else todo[todo["completo"].astype(str).str.lower() == "true"]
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

    # MOS media ± IC 95 % por traza, video y algoritmo
    orden, _ = orden_y_paleta(df)
    g = df.groupby(["traza", "video", "algoritmo"])["mos_final"]
    t = g.agg(["mean", "std", "count"]).reset_index()
    from scipy import stats as _st
    t["ic95"] = t.apply(lambda r: _st.t.ppf(0.975, r["count"] - 1) * r["std"] / np.sqrt(r["count"])
                        if r["count"] > 1 else 0.0, axis=1)
    t["texto"] = t.apply(lambda r: f"{r['mean']:.2f} ± {r['ic95']:.2f}".replace(".", ","), axis=1)
    tabla = t.pivot_table(index=["traza", "video"], columns="algoritmo", values="texto", aggfunc="first")
    tabla = tabla[[o for o in orden if o in tabla.columns]].reset_index()
    tabla["tipo"] = tabla["video"].map(TIPOS).fillna("")
    pos_v = {v: i for i, v in enumerate(orden_videos(df))}
    pos_t = {t: i for i, t in enumerate(TRAZAS)}
    tabla = tabla.sort_values(["traza", "video"], key=lambda c: c.map(pos_t if c.name == "traza" else pos_v).fillna(99))
    tabla = tabla[["traza", "video", "tipo"] + [o for o in orden if o in tabla.columns]]
    tabla["video"] = tabla["video"].map(lambda v: NOMBRES.get(v, v))
    tabla.to_csv(salida / "tabla_mos_ic95_tesis.csv", index=False, sep=a.sep, encoding="utf-8-sig")

    for traza, sub in df.groupby("traza"):
        medias = (sub.groupby(["video", "algoritmo"])[["mos_final", "bitrate_prom_kbps", "tiempo_interrupciones_s",
                                                      "n_interrupciones", "n_cambios_calidad"]].mean().round(2))
        print(f"\n=== {traza} (media) ===")
        print(medias.to_string())

    print("\nFiguras:")
    figuras(df, salida / "figuras")
    print(f"\nListo. Resultados en: {salida}")


if __name__ == "__main__":
    main()