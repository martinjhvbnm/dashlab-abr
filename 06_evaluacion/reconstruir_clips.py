#!/usr/bin/env python3
"""
reconstruir_clips.py
====================

Reconstruye, para la encuesta subjetiva, la sesión que vio el cliente en una repetición
representativa de cada algoritmo: la más cercana a la media de MOS del algoritmo, con
la calidad de cada segmento, el retardo inicial y las interrupciones como imagen congelada.

Uso
---
    python reconstruir_clips.py
    python reconstruir_clips.py --verificar

Por defecto lee corridas/, videos/ y resultados_objetivos/metricas_por_experimento.csv,
y guarda clips/v01.mp4 ... v10.mp4 y clips/clave_clips.csv (la clave no se publica).
"""
import argparse
import csv
import importlib.util
import json
import random
import re
import shutil
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path

import numpy as np
import pandas as pd

NS = {"m": "urn:mpeg:dash:schema:mpd:2011"}
ORDEN = ["BOLA", "Throughput", "Pensieve", "Comyco", "Sin ABR"]


def cargar_evaluacion(ruta):
    """Importa evaluacion_objetiva.py para reutilizar la línea de tiempo que se entrega a P.1203."""
    spec = importlib.util.spec_from_file_location("evaluacion_objetiva", ruta)
    ev = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(ev)
    nan = {"mos_final": np.nan, "mos_sin_interrupciones": np.nan, "mos_interrupciones": np.nan}
    # Solo se usa la línea de tiempo (segmentos e interrupciones) que se entrega a P.1203
    ev.calcular_mos = lambda segs, stalls, a: (nan, {"I13": {"segments": segs}, "I23": {"stalling": stalls}})
    return ev


# ---------------------------------------------------------------------------
# MPD: lista de archivos por calidad
# ---------------------------------------------------------------------------
def plantilla(p, rep, num=None, t=None):
    """Sustituye los identificadores de una plantilla DASH ($RepresentationID$, $Number$, $Time$)."""
    p = p.replace("$RepresentationID$", rep.get("id")).replace("$Bandwidth$", rep.get("bandwidth", ""))
    if num is not None:
        p = re.sub(r"\$Number(%0\d+d)?\$", lambda m: (m.group(1) % num) if m.group(1) else str(num), p)
    if t is not None:
        p = re.sub(r"\$Time(%0\d+d)?\$", lambda m: (m.group(1) % t) if m.group(1) else str(t), p)
    return p


def calidades_mpd(carpeta):
    """Devuelve, por calidad, el bitrate, la resolución y la lista de segmentos del MPD."""
    raiz = ET.parse(carpeta / "manifest.mpd").getroot()
    salida = []
    for aset in raiz.iter("{%s}AdaptationSet" % NS["m"]):
        tpl_a = aset.find("m:SegmentTemplate", NS)
        for rep in aset.findall("m:Representation", NS):
            if not rep.get("width"):
                continue
            tpl = rep.find("m:SegmentTemplate", NS)
            tpl = tpl if tpl is not None else tpl_a
            num, t, segs = int(tpl.get("startNumber", 1)), 0, []
            linea = tpl.find("m:SegmentTimeline", NS)
            if linea is not None:
                for s in linea.findall("m:S", NS):
                    t = int(s.get("t", t))
                    for _ in range(int(s.get("r", 0)) + 1):
                        segs.append(plantilla(tpl.get("media"), rep, num, t))
                        num += 1
                        t += int(s.get("d"))
            else:
                raise ValueError("MPD sin SegmentTimeline: no soportado")
            salida.append({"kbps": int(rep.get("bandwidth")) / 1000, "w": int(rep.get("width")),
                           "h": int(rep.get("height")), "init": plantilla(tpl.get("initialization"), rep),
                           "segs": segs})
    salida.sort(key=lambda r: r["kbps"])  # mismo orden que los índices de dash.js
    return salida


# ---------------------------------------------------------------------------
# Selección de la repetición representativa
# ---------------------------------------------------------------------------
def elegir(df, firmas):
    """Elige por video y algoritmo la repetición representativa, sin repetir sesiones idénticas."""
    feats = ["bitrate_prom_kbps", "tiempo_interrupciones_s", "n_interrupciones", "n_cambios_calidad"]
    elegidas = []
    for video, dv in df.groupby("video"):
        sd = dv[feats].std(ddof=0).replace(0, 1)          # escala común del video
        usadas = set()
        for alg in sorted(dv["algoritmo"].unique(), key=lambda x: ORDEN.index(x) if x in ORDEN else 99):
            g = dv[dv["algoritmo"] == alg].copy()
            g["dist_metricas"] = np.sqrt((((g[feats] - g[feats].mean()) / sd) ** 2).sum(axis=1))
            con_mos = "mos_final" in g and g["mos_final"].notna().all()
            if con_mos:
                g["dist_mos"] = (g["mos_final"] - g["mos_final"].mean()).abs()
                g = g.sort_values("dist_mos")
                # entre las 3 más cercanas en MOS, la más típica en las demás métricas; luego el resto
                ranking = pd.concat([g.head(3).sort_values("dist_metricas"), g.iloc[3:]])
            else:
                ranking = g.sort_values("dist_metricas")
            for _, fila in ranking.iterrows():
                if firmas[fila["experimento"]] not in usadas:
                    break
            usadas.add(firmas[fila["experimento"]])
            fila = fila.copy()
            if con_mos:
                fila["mos_media_alg"] = g["mos_final"].mean()
            for f in feats:
                fila[f + "_media_alg"] = g[f].mean()
            elegidas.append(fila)
    return pd.DataFrame(elegidas)


# ---------------------------------------------------------------------------
# Reconstrucción
# ---------------------------------------------------------------------------
def ff(args):
    """Ejecuta ffmpeg y detiene el script si falla."""
    subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y"] + args, check=True)


def icono_carga(carpeta, lado, n=24):
    """Genera la secuencia PNG del círculo de carga."""
    from PIL import Image, ImageDraw
    carpeta.mkdir(parents=True, exist_ok=True)
    s = lado * 4
    for i in range(n):
        im = Image.new("RGBA", (s, s), (0, 0, 0, 0))
        d = ImageDraw.Draw(im)
        g = s // 10
        d.ellipse([g, g, s - g, s - g], outline=(255, 255, 255, 70), width=g)
        a0 = i * 360 / n
        d.arc([g, g, s - g, s - g], a0, a0 + 100, fill=(255, 255, 255, 230), width=g)
        im.resize((lado, lado), Image.LANCZOS).save(carpeta / f"c{i:02d}.png")
    return carpeta / "c%02d.png"


def verificar_transparencia(reproducido, tmp, crf, fps):
    """Mide con VMAF (o SSIM) cuánto cambia la sesión al recodificarla."""
    prueba = tmp / "prueba.mp4"
    ff(["-i", str(reproducido), "-r", str(fps), "-c:v", "libx264", "-preset", "slow", "-crf", str(crf),
        "-profile:v", "high", "-pix_fmt", "yuv420p", "-an", str(prueba)])
    r = subprocess.run(["ffmpeg", "-hide_banner", "-y", "-i", "prueba.mp4", "-i", "reproducido.mkv",
                        "-lavfi", "[0:v][1:v]libvmaf=log_fmt=json:log_path=vmaf.json:n_threads=4",
                        "-f", "null", "-"], cwd=tmp, capture_output=True, text=True)
    if r.returncode == 0 and (tmp / "vmaf.json").exists():
        fr = json.loads((tmp / "vmaf.json").read_text())["frames"]
        v = np.array([f["metrics"]["vmaf"] for f in fr])
        return {"vmaf_media": round(float(v.mean()), 2), "vmaf_p5": round(float(np.percentile(v, 5)), 2)}
    r = subprocess.run(["ffmpeg", "-hide_banner", "-y", "-i", "prueba.mp4", "-i", "reproducido.mkv",
                        "-lavfi", "[0:v][1:v]ssim", "-f", "null", "-"], cwd=tmp, capture_output=True, text=True)
    m = re.search(r"All:([\d.]+)", r.stderr)
    return {"ssim": round(float(m.group(1)), 4) if m else None}


def reconstruir(fila, linea, calidades, carpeta_video, salida, W, H, crf, fps, icono, verificar=False):
    """Arma el clip de una sesión: segmentos reproducidos, retardo inicial e interrupciones."""
    segs = linea["I13"]["segments"]
    stalls = sorted(linea["I23"]["stalling"])
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        partes = []
        for k, s in enumerate(segs):
            q = min(range(len(calidades)), key=lambda i: abs(calidades[i]["kbps"] - s["bitrate"]))
            c = calidades[q]
            mp4 = tmp / f"s{k:03d}.mp4"
            with open(mp4, "wb") as o:
                for f in (c["init"], c["segs"][k]):
                    o.write((carpeta_video / f).read_bytes())
            out = tmp / f"d{k:03d}.mkv"
            # Escalado como lo hace el navegador al mostrar una calidad menor a pantalla completa
            ff(["-i", str(mp4), "-t", f"{s['duration']:.3f}",
                "-vf", f"setpts=PTS-STARTPTS,scale={W}:{H}:flags=bicubic,fps={fps},format=yuv420p",
                "-an", "-c:v", "libx264", "-preset", "veryfast", "-crf", "8", str(out)])
            partes.append(out)
        lista = tmp / "lista.txt"
        lista.write_text("".join(f"file '{p.as_posix()}'\n" for p in partes))
        reproducido = tmp / "reproducido.mkv"
        ff(["-f", "concat", "-safe", "0", "-i", str(lista), "-c", "copy", str(reproducido)])
        dur = sum(s["duration"] for s in segs)
        calidad = verificar_transparencia(reproducido, tmp, crf, fps) if verificar else {}

        # Cortes en las posiciones de las interrupciones y relleno congelado
        inicial = sum(d for p, d in stalls if p <= 0.01)
        medias = [(p, d) for p, d in stalls if p > 0.01]
        cortes = [0.0] + [p for p, _ in medias] + [dur]
        filtros, etiquetas, ventanas, t_out = [], [], [], 0.0
        if inicial > 0:
            ventanas.append((0.0, inicial))
            t_out = inicial
        for i in range(len(cortes) - 1):
            a, b = cortes[i], cortes[i + 1]
            f = f"[0:v]trim=start={a:.3f}:end={b:.3f},setpts=PTS-STARTPTS"
            pad = []                                   # un solo tpad: dos encadenados pierden el inicio
            if i == 0 and inicial > 0:
                pad.append(f"start_mode=add:start_duration={inicial:.3f}:color=black")
            t_out += b - a
            if i < len(medias):
                d = medias[i][1]
                pad.append(f"stop_mode=clone:stop_duration={d:.3f}")
                ventanas.append((t_out, t_out + d))
                t_out += d
            if pad:
                f += ",tpad=" + ":".join(pad)
            filtros.append(f + f"[p{i}]")
            etiquetas.append(f"[p{i}]")
        filtros.append("".join(etiquetas) + f"concat=n={len(etiquetas)}:v=1:a=0[base]")
        entradas = ["-i", str(reproducido)]
        if icono and ventanas:
            en = "+".join(f"between(t,{a:.3f},{b:.3f})" for a, b in ventanas)
            entradas += ["-framerate", "24", "-stream_loop", "-1", "-i", str(icono)]
            filtros.append(f"[base][1:v]overlay=(W-w)/2:(H-h)/2:shortest=1:enable='{en}',format=yuv420p[v]")
        else:
            filtros.append("[base]format=yuv420p[v]")
        ff(entradas + ["-filter_complex", ";".join(filtros), "-map", "[v]", "-r", str(fps),
                       "-c:v", "libx264", "-preset", "slow", "-crf", str(crf), "-profile:v", "high",
                       "-pix_fmt", "yuv420p", "-movflags", "+faststart", "-an", str(salida)])
    return t_out, calidad


def main():
    """Selecciona las repeticiones, genera los clips y guarda la clave."""
    ap = argparse.ArgumentParser()
    ap.add_argument("--resultados", default="corridas")
    ap.add_argument("--videos", default="videos", help="Carpeta con <video_id>/manifest.mpd y segmentos")
    ap.add_argument("--traza", default="traza_baja")
    ap.add_argument("--video", action="append", default=None, help="video_id:experimento (en orden)")
    ap.add_argument("--mos", default=str(Path("resultados_objetivos") / "metricas_por_experimento.csv"))
    ap.add_argument("--evaluacion", default=str(Path(__file__).with_name("evaluacion_objetiva.py")))
    ap.add_argument("--salida", default="clips")
    ap.add_argument("--ancho", type=int, default=1920)
    ap.add_argument("--alto", type=int, default=1080)
    ap.add_argument("--crf", type=int, default=23)
    ap.add_argument("--fps", type=float, default=None, help="Por defecto, el del MPD")
    ap.add_argument("--sin-icono", action="store_true")
    ap.add_argument("--verificar", action="store_true",
                    help="Mide con VMAF (o SSIM) que la recodificación final no degrade la sesión")
    ap.add_argument("--semilla", type=int, default=2026)
    ap.add_argument("--solo-seleccion", action="store_true")
    a = ap.parse_args()

    ev = cargar_evaluacion(a.evaluacion)
    opc = argparse.Namespace(seg_dur=None, fps=None, pantalla="1920x1080", dispositivo="pc", sin_inicio=False)
    videos = [v.split(":") for v in (a.video or ["ducks_60s:almacenado", "noticiass_60s:en_vivo"])]
    base = Path(a.resultados)
    ctx0 = {"base": base, "script": Path(a.evaluacion).parent, "videos": Path(a.videos),
            "servidor": None, "cache": {}}

    filas, lineas = [], {}
    for ruta in sorted(base.rglob("*.json")):
        d = ev.cargar(ruta)
        if not d or d.get("network_trace", ruta.parent.name) != a.traza:
            continue
        if d.get("video_id") not in [v for v, _ in videos]:
            continue
        fila, linea = ev.analizar(d, opc, {**ctx0, "ruta": ruta, "traza_defecto": ruta.parent.name})
        if not fila["completo"]:
            continue
        fila["archivo"] = str(ruta)
        filas.append(fila)
        lineas[fila["experimento"]] = linea
    df = pd.DataFrame(filas)
    if df.empty:
        sys.exit("No se encontraron JSON para esa traza y esos videos")
    if a.mos and Path(a.mos).exists():
        mos = pd.read_csv(a.mos)[["experimento", "mos_final"]]
        df = df.drop(columns=["mos_final"]).merge(mos, on="experimento", how="left")
        faltan = df["mos_final"].isna().sum()
        if faltan:
            print(f"AVISO: {faltan} repeticiones sin MOS en {a.mos}")
    firmas = {k: (tuple(round(x["bitrate"]) for x in v["I13"]["segments"]),
                  tuple((round(a, 1), round(b, 1)) for a, b in v["I23"]["stalling"])) for k, v in lineas.items()}
    sel = elegir(df, firmas)
    sel["orden_alg"] = sel["algoritmo"].map(ORDEN.index)
    salida = Path(a.salida)
    salida.mkdir(parents=True, exist_ok=True)

    rnd = random.Random(a.semilla)
    clave, n = [], 1
    lado = round(a.alto * 0.09)
    icono = None if a.sin_icono else icono_carga(salida / "_icono", lado)
    for video, exp in videos:
        sv = sel[sel["video"] == video].sort_values("orden_alg")
        filas_v = list(sv.itertuples(index=False))
        rnd.shuffle(filas_v)                              # el nombre del archivo no revela el algoritmo
        for f in filas_v:
            nombre = f"v{n:02d}"
            n += 1
            reg = {"clip": nombre, "experimento": exp, "video": video, "traza": a.traza,
                   "algoritmo": f.algoritmo, "repeticion": int(f.run), "archivo_json": Path(f.archivo).name,
                   "mos_final": round(getattr(f, "mos_final", np.nan), 3),
                   "mos_media_algoritmo": round(getattr(f, "mos_media_alg", np.nan), 3),
                   "bitrate_prom_kbps": f.bitrate_prom_kbps,
                   "bitrate_media_algoritmo": round(f.bitrate_prom_kbps_media_alg, 1),
                   "n_interrupciones": f.n_interrupciones,
                   "tiempo_interrupciones_s": f.tiempo_interrupciones_s,
                   "tiempo_interrupciones_media_algoritmo": round(f.tiempo_interrupciones_s_media_alg, 2),
                   "n_cambios_calidad": f.n_cambios_calidad,
                   "retardo_inicio_s": f.retardo_inicio_s}
            if not a.solo_seleccion:
                carpeta = Path(a.videos) / video
                cal = calidades_mpd(carpeta)
                fps = a.fps or ev.parsear_mpd((carpeta / "manifest.mpd").read_text(encoding="utf-8"))["reps"][0]["fps"] or 30
                durac, calidad = reconstruir(f, lineas[f.experimento], cal, carpeta, salida / f"{nombre}.mp4",
                                             a.ancho, a.alto, a.crf, fps, icono, a.verificar)
                reg["duracion_clip_s"] = round(durac, 2)
                reg["resolucion_salida"] = f"{a.ancho}x{a.alto}"
                reg["crf"] = a.crf
                reg.update(calidad)
                reg["tamano_MB"] = round((salida / f"{nombre}.mp4").stat().st_size / 1e6, 1)
                extra = "  ".join(f"{k} {v}" for k, v in calidad.items())
                print(f"{nombre}: {video} {f.algoritmo:<10} run{int(f.run):02d}  {durac:5.1f} s  "
                      f"{reg['tamano_MB']:6.1f} MB  {extra}")
            clave.append(reg)
    with open(salida / "clave_clips.csv", "w", newline="", encoding="utf-8") as o:
        w = csv.DictWriter(o, fieldnames=list(dict.fromkeys(k for r in clave for k in r)))
        w.writeheader()
        w.writerows(clave)
    shutil.rmtree(salida / "_icono", ignore_errors=True)
    print(f"\nClave guardada en {salida / 'clave_clips.csv'} (NO publicarla con la encuesta)")


if __name__ == "__main__":
    main()
