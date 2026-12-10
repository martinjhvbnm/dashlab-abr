# -*- coding: utf-8 -*-
"""
run_dct_ladder.py
=================

Escalera de bitrate por complejidad espacio-temporal. Mide la energía de alta frecuencia
de la DCT en bloques de 8x8 de cada cuadro (E_s) y de la diferencia entre cuadros (E_t),
las combina en un índice de complejidad C = 0.6*E_s + 0.4*E_t normalizado, y asigna a
cada bitrate la mayor resolución cuyo bitrate mínimo B_min = B_ref*(0.5 + 1.5*C) cumple.
Al final codifica cada par resolución-bitrate con FFmpeg (H.264, GoP de 2 s).

Uso
---
    python run_dct_ladder.py

Los videos .y4m se leen de VideosNuevos/Procesados/ junto a este script, y los resultados
(analysis/ y encoded/) se guardan en DCT_Energy_Dynamic_Ladder_v3_nuevos/.
"""
import os, re, csv, json, subprocess
from pathlib import Path
from collections import deque, Counter
import numpy as np
from scipy.fft import dctn

# --------------------------------------------------------------------------
# Configuración
# --------------------------------------------------------------------------
BASE_DIR     = Path(__file__).resolve().parent
VIDEO_DIR    = BASE_DIR / "VideosNuevos" / "Procesados"
OUTPUT_DIR   = BASE_DIR / "DCT_Energy_Dynamic_Ladder_v3_nuevos"

SAMPLES_EVERY = 5
BITRATES_KBPS = [300, 600, 1200, 2500, 5000]

RESOLUTIONS = [
    ("144p", 256, 144),
    ("176p", 320, 176),
    ("240p", 426, 240),
    ("360p", 640, 360),
    ("480p", 854, 480),
    ("720p", 1280, 720),
    ("1080p", 1920, 1080),
]

REF_BITRATES_KBPS = {
    "144p": 100,
    "176p": 150,
    "240p": 235,
    "360p": 375,
    "480p": 750,
    "720p": 1500,
    "1080p": 3000,
}

FACTOR_LOW  = 0.5
FACTOR_HIGH = 2.0

GOP_SEC = 2
FFMPEG  = "ffmpeg"

VIDEOS = [
    "deportes.y4m",
    "entrevista.y4m",
    "noticiass.y4m",
    "sports.y4m",
]

# --------------------------------------------------------------------------
# Lectura del video
# --------------------------------------------------------------------------
def parse_y4m_header(path):
    """Lee la cabecera de un .y4m y devuelve ancho, alto, fps y bytes de croma por cuadro."""
    with open(path, 'rb') as f:
        header = b''
        while not header.endswith(b'\n'):
            c = f.read(1)
            if not c: raise ValueError("Header incompleto")
            header += c
    h = header.decode('ascii', errors='ignore')
    w   = int(re.search(r'W(\d+)', h).group(1))
    hgt = int(re.search(r'H(\d+)', h).group(1))
    n, d = map(int, re.search(r'F(\d+):(\d+)', h).groups())
    fps = n / d
    m = re.search(r'C(\w+)', h)
    chroma = m.group(1) if m else "420jpeg"
    if   chroma.startswith("420"):  cbytes = (w // 2) * (hgt // 2) * 2
    elif chroma.startswith("422"):  cbytes = (w // 2) * hgt * 2
    elif chroma.startswith("444"):  cbytes = w * hgt * 2
    elif chroma.startswith("mono"): cbytes = 0
    else:                           cbytes = (w // 2) * (hgt // 2) * 2
    return w, hgt, fps, cbytes

def iter_y_frames(path, w, h, cbytes):
    """Recorre el .y4m y entrega la luminancia (Y) de cada cuadro."""
    frame_bytes = w * h
    total = frame_bytes + cbytes
    with open(path, 'rb') as f:
        buf = b''
        while not buf.endswith(b'\n'):
            buf += f.read(1)
        idx = 0
        while True:
            marker = f.read(6)
            if len(marker) < 6: return
            if not marker.startswith(b'FRAME'): return
            data = f.read(total)
            if len(data) < total: return
            yield idx, np.frombuffer(data[:frame_bytes], dtype=np.uint8).reshape(h, w)
            idx += 1

# --------------------------------------------------------------------------
# Energía DCT y complejidad
# --------------------------------------------------------------------------
def spatial_energy(Y):
    """Energía media de alta frecuencia de la DCT 8x8 de un cuadro (E_s)."""
    h, w = Y.shape
    hb, wb = h // 8, w // 8
    Yf = Y[:hb*8, :wb*8].astype(np.float32) - 128.0
    blocks = Yf.reshape(hb, 8, wb, 8).transpose(0, 2, 1, 3)
    d = dctn(blocks, axes=(2, 3), norm='ortho')
    e = (np.sum(d[:, :, 1:, 1:]**2)
         + np.sum(d[:, :, 1:, 0]**2)
         + np.sum(d[:, :, 0, 1:]**2))
    return float(e / (hb * wb))

def temporal_energy(Y_prev, Y_curr):
    """Energía media de alta frecuencia de la DCT 8x8 de la diferencia entre dos cuadros (E_t)."""
    diff = Y_curr.astype(np.float32) - Y_prev.astype(np.float32)
    h, w = diff.shape
    hb, wb = h // 8, w // 8
    blocks = diff[:hb*8, :wb*8].reshape(hb, 8, wb, 8).transpose(0, 2, 1, 3)
    D = dctn(blocks, axes=(2, 3), norm='ortho')
    e = (np.sum(D[:, :, 1:, 1:]**2)
         + np.sum(D[:, :, 1:, 0]**2)
         + np.sum(D[:, :, 0, 1:]**2))
    return float(e / (hb * wb))

def extract_features(video_path):
    """Calcula E_s y E_t cada SAMPLES_EVERY cuadros de un video."""
    w, h, fps, cbytes = parse_y4m_header(video_path)
    offset = max(1, int(round(fps / 30.0)))
    buf = deque(maxlen=offset + 1)
    Es_list, Et_list = [], []
    for idx, Y in iter_y_frames(video_path, w, h, cbytes):
        buf.append(Y)
        if idx % SAMPLES_EVERY == 0:
            Es_list.append(spatial_energy(Y))
            if len(buf) == offset + 1:
                Et_list.append(temporal_energy(buf[0], Y))
    return {"width": w, "height": h, "fps": fps,
            "Es_list": Es_list, "Et_list": Et_list}

def norm_log(x, p10, p90):
    """Normaliza un valor entre 0 y 1 en escala logarítmica con los percentiles 10 y 90."""
    v = np.log1p(max(0.0, x))
    return float(np.clip((v - p10) / max(1e-9, p90 - p10), 0.0, 1.0))

# --------------------------------------------------------------------------
# Construcción de la escalera
# --------------------------------------------------------------------------
def candidates_for(source_w, source_h):
    """Resoluciones candidatas que no superan la del video original."""
    cands = [(lab, rw, rh) for lab, rw, rh in RESOLUTIONS
             if rw <= source_w and rh <= source_h]
    if (source_w, source_h) not in [(rw, rh) for _, rw, rh in cands]:
        cands.append(("source", source_w, source_h))
    return cands

def ref_bitrate_for(rw, rh):
    """Bitrate de referencia para una resolución que no está en la tabla, escalado por área."""
    best_lab = min(REF_BITRATES_KBPS.keys(),
                   key=lambda l: abs((RESOLUTIONS[[r[0] for r in RESOLUTIONS].index(l)][1] *
                                     RESOLUTIONS[[r[0] for r in RESOLUTIONS].index(l)][2]) - rw*rh))
    ref_wh = next((x for x in RESOLUTIONS if x[0] == best_lab), ("", rw, rh))
    ref_b  = REF_BITRATES_KBPS[best_lab]
    scale  = (rw*rh) / (ref_wh[1]*ref_wh[2])
    return ref_b * scale

def predict_ladder(C, source_w, source_h):
    """Asigna a cada bitrate la mayor resolución cuyo bitrate mínimo se cumple para la complejidad C."""
    cands = candidates_for(source_w, source_h)
    factor = FACTOR_LOW + (FACTOR_HIGH - FACTOR_LOW) * C
    ladder = {}
    for b_kbps in BITRATES_KBPS:
        fits = []
        for lab, rw, rh in cands:
            if lab == "source":
                ref_b = ref_bitrate_for(rw, rh)
            else:
                ref_b = REF_BITRATES_KBPS[lab]
            B_min = ref_b * factor
            if b_kbps >= B_min:
                fits.append((lab, rw, rh))
        if fits:
            fits.sort(key=lambda x: x[1]*x[2], reverse=True)
            ladder[b_kbps] = fits[0]
        else:
            cands_sorted = sorted(cands, key=lambda x: x[1]*x[2])
            ladder[b_kbps] = cands_sorted[0]
    return ladder

def consolidate(per_segment):
    """Combina las escaleras de todas las muestras por votación y elimina resoluciones repetidas."""
    final = {}
    for b in BITRATES_KBPS:
        votes = [seg[b][0] for seg in per_segment]
        mode = Counter(votes).most_common(1)[0][0]
        for seg in per_segment:
            if seg[b][0] == mode:
                final[b] = seg[b]
                break
    keep = {}
    prev_res = None
    for b in sorted(final.keys()):
        res = final[b][0]
        if res == prev_res:
            continue
        keep[b] = final[b]
        prev_res = res
    return keep

# --------------------------------------------------------------------------
# Codificación
# --------------------------------------------------------------------------
def encode_pair(src, out, rw, rh, b_kbps, fps):
    """Codifica un par resolución-bitrate con FFmpeg (H.264, GoP fijo)."""
    gop = max(1, int(round(fps * GOP_SEC)))
    cmd = [FFMPEG, "-y", "-i", str(src),
           "-vf", f"scale={rw}:{rh}:flags=lanczos",
           "-c:v", "libx264", "-preset", "medium",
           "-b:v", f"{b_kbps}k",
           "-maxrate", f"{int(b_kbps*1.2)}k",
           "-bufsize", f"{int(b_kbps*2)}k",
           "-g", str(gop), "-keyint_min", str(gop),
           "-sc_threshold", "0",
           "-force_key_frames", f"expr:gte(t,n_forced*{GOP_SEC})",
           "-pix_fmt", "yuv420p", "-an", str(out)]
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0:
        print(r.stderr[-400:])
    return r.returncode == 0

# --------------------------------------------------------------------------
# Programa principal
# --------------------------------------------------------------------------
def main():
    """Analiza los videos, calcula la escalera de cada uno y codifica sus representaciones."""
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    (OUTPUT_DIR / "analysis").mkdir(exist_ok=True)
    (OUTPUT_DIR / "encoded").mkdir(exist_ok=True)

    feats_all = {}
    for vname in VIDEOS:
        vpath = VIDEO_DIR / vname
        if not vpath.exists():
            print(f"[SKIP] {vname} no encontrado"); continue
        print(f"\n[ANALYZE] {vname}")
        f = extract_features(vpath)
        print(f"   header: {f['width']}x{f['height']} @ {f['fps']:.2f} fps, {len(f['Es_list'])} muestras")
        print(f"   Es_mean={np.mean(f['Es_list']):.1f}  Et_mean={np.mean(f['Et_list']):.1f}")
        feats_all[vname] = f
        with open(OUTPUT_DIR / "analysis" / f"features_{vpath.stem}.json", "w") as fp:
            json.dump({"width": f["width"], "height": f["height"], "fps": f["fps"],
                       "Es_mean": float(np.mean(f["Es_list"])),
                       "Et_mean": float(np.mean(f["Et_list"]))}, fp, indent=2)

    if not feats_all:
        print("Nada que procesar."); return

    Es_all = [x for f in feats_all.values() for x in f["Es_list"]]
    Et_all = [x for f in feats_all.values() for x in f["Et_list"]]
    logEs = np.log1p(np.array(Es_all, dtype=np.float64))
    logEt = np.log1p(np.array(Et_all, dtype=np.float64))
    p10_Es, p90_Es = np.percentile(logEs, [10, 90])
    p10_Et, p90_Et = np.percentile(logEt, [10, 90])
    print(f"\n[PERCENTILES GLOBALES log] "
          f"Es p10={p10_Es:.3f} p90={p90_Es:.3f} | "
          f"Et p10={p10_Et:.3f} p90={p90_Et:.3f}")

    summary = {}
    for vname, f in feats_all.items():
        w, h, fps = f["width"], f["height"], f["fps"]
        C_list = []
        segs = []
        for Es, Et in zip(f["Es_list"], f["Et_list"]):
            Cs = norm_log(Es, p10_Es, p90_Es)
            Ct = norm_log(Et, p10_Et, p90_Et)
            C = 0.6 * Cs + 0.4 * Ct
            C_list.append(C)
            segs.append(predict_ladder(C, w, h))

        final = consolidate(segs)
        C_mean = float(np.mean(C_list))
        C_max  = float(np.max(C_list))
        summary[vname] = {
            "source": f"{w}x{h}@{fps:.2f}fps",
            "C_mean": C_mean,
            "C_max":  C_max,
            "final_ladder": {str(b): list(v) for b, v in final.items()}
        }
        print(f"\n[COMPLEJIDAD {vname}] C_mean={C_mean:.3f}  C_max={C_max:.3f}  "
              f"(dispersion={C_max-C_mean:.3f})")
        print(f"[LADDER] {vname}  (fuente {w}x{h}@{fps:.1f}fps)")
        for b, (lab, rw, rh) in sorted(final.items()):
            print(f"   {b:>5} kbps -> {lab:>7}  ({rw}x{rh})")

    with open(OUTPUT_DIR / "analysis" / "ladder_summary.json", "w") as fp:
        json.dump(summary, fp, indent=2)

    with open(OUTPUT_DIR / "analysis" / "ladder.csv", "w", newline="") as fp:
        writer = csv.writer(fp)
        writer.writerow(["video", "bitrate_kbps", "resolution", "width", "height",
                         "C_mean", "C_max", "dispersion"])
        for vname, info in summary.items():
            for b_str, (lab, rw, rh) in info["final_ladder"].items():
                writer.writerow([vname, b_str, lab, rw, rh,
                                 f"{info['C_mean']:.3f}", f"{info['C_max']:.3f}",
                                 f"{info['C_max']-info['C_mean']:.3f}"])

    print("\n[ENCODE] Codificando pares con GOP fijo (2 s)...")
    for vname, info in summary.items():
        vpath = VIDEO_DIR / vname
        f = feats_all[vname]
        out_dir = OUTPUT_DIR / "encoded" / vpath.stem
        out_dir.mkdir(parents=True, exist_ok=True)
        for b_str, (lab, rw, rh) in info["final_ladder"].items():
            b_kbps = int(b_str)
            out_file = out_dir / f"{lab}_{b_kbps}k.mp4"
            if out_file.exists():
                print(f"   [skip] {out_file.name}"); continue
            ok = encode_pair(vpath, out_file, rw, rh, b_kbps, f["fps"])
            print(f"[{'OK ' if ok else 'FAIL'}] {vpath.stem}/{out_file.name}")

    print(f"\n[DONE] Resultados en {OUTPUT_DIR}")

if __name__ == "__main__":
    main()