#!/usr/bin/env python3
"""
verificar_bucles.py
===================

Compara cada video DASH original con su versión en bucle (resolución, bitrate declarado
y real, segmentos y duración) y verifica con ffprobe que el bucle se decodifica sin saltos.

Uso
---
    python verificar_bucles.py <carpeta_originales> <carpeta_bucles> akiyo FourPeople ...
"""
import sys, re, subprocess, tempfile, xml.etree.ElementTree as ET
from pathlib import Path

NS = 'urn:mpeg:dash:schema:mpd:2011'; N = {'m': NS}


# --------------------------------------------------------------------------
# Lectura del MPD
# --------------------------------------------------------------------------
def iso(d):
    """Convierte una duración ISO 8601 del MPD (p. ej. PT1M0.5S) a segundos."""
    m = re.match(r'PT(?:(\d+)H)?(?:(\d+)M)?(?:([\d.]+)S)?', d or '')
    return sum(float(x or 0) * k for x, k in zip(m.groups(), (3600, 60, 1)))


def nombre(p, rep, num=None, t=None):
    """Sustituye los identificadores de una plantilla DASH ($RepresentationID$, $Number$, $Time$)."""
    p = p.replace('$RepresentationID$', rep.get('id')).replace('$Bandwidth$', rep.get('bandwidth', ''))
    if num is not None:
        p = re.sub(r'\$Number(%0\d+d)?\$', lambda m: (m.group(1) % num) if m.group(1) else str(num), p)
    if t is not None:
        p = re.sub(r'\$Time(%0\d+d)?\$', lambda m: (m.group(1) % t) if m.group(1) else str(t), p)
    return p


def leer(carpeta):
    """Lee el MPD de una carpeta y devuelve su duración y los datos de cada calidad."""
    raiz = ET.parse(carpeta / 'manifest.mpd').getroot()
    dur = iso(raiz.get('mediaPresentationDuration'))
    reps = []
    for aset in raiz.iter('{%s}AdaptationSet' % NS):
        tpl_a = aset.find('m:SegmentTemplate', N)
        for rep in aset.findall('m:Representation', N):
            tpl = rep.find('m:SegmentTemplate', N)
            tpl = tpl if tpl is not None else tpl_a
            ts = float(tpl.get('timescale', 1)); num = int(tpl.get('startNumber', 1)); t = 0
            segs = []; durs = []
            for s in tpl.find('m:SegmentTimeline', N).findall('m:S', N):
                if s.get('t') is not None:
                    t = int(s.get('t'))
                d = int(s.get('d'))
                for _ in range(int(s.get('r', 0)) + 1):
                    segs.append(nombre(tpl.get('media'), rep, num, t)); durs.append(d / ts); num += 1; t += d
            init = nombre(tpl.get('initialization'), rep)
            bytes_ = sum((carpeta / f).stat().st_size for f in segs)
            reps.append({
                'res': f"{rep.get('width') or aset.get('width')}x{rep.get('height') or aset.get('height')}",
                'bw': int(rep.get('bandwidth', 0)) / 1000,
                'real': bytes_ * 8 / dur / 1000 if dur else 0,
                'seg': sum(durs) / len(durs), 'nseg': len(segs),
                'init': carpeta / init, 'segs': [carpeta / f for f in segs]})
    return dur, reps


# --------------------------------------------------------------------------
# Verificación
# --------------------------------------------------------------------------
def continuidad(rep):
    """Une los segmentos de una calidad y revisa huecos de tiempo y errores de decodificación."""
    with tempfile.TemporaryDirectory() as tmp:
        f = Path(tmp) / 'r.mp4'
        with open(f, 'wb') as o:
            for p in [rep['init']] + rep['segs']:
                o.write(p.read_bytes())
        r = subprocess.run(['ffprobe', '-v', 'error', '-select_streams', 'v:0', '-show_entries',
                            'packet=pts_time', '-of', 'csv=p=0', str(f)], capture_output=True, text=True)
        pts = sorted(float(x.strip().rstrip(',')) for x in r.stdout.split() if x.strip().rstrip(',') not in ('', 'N/A'))
        if len(pts) < 2:
            return 'sin fotogramas'
        paso = sorted(b - a for a, b in zip(pts, pts[1:]))[len(pts) // 2]
        huecos = sum(1 for a, b in zip(pts, pts[1:]) if b - a > 1.5 * paso or b - a <= 0)
        dec = subprocess.run(['ffmpeg', '-v', 'error', '-i', str(f), '-f', 'null', '-'],
                             capture_output=True, text=True)
        estado = 'OK' if not huecos and not dec.stderr.strip() else 'REVISAR'
        return f'{estado}: {len(pts)} fotogramas, {pts[0]:.2f}-{pts[-1] + paso:.2f} s, huecos={huecos}, errores_decodif={len(dec.stderr.splitlines())}'


# --------------------------------------------------------------------------
# Programa principal
# --------------------------------------------------------------------------
origen, bucles = Path(sys.argv[1]), Path(sys.argv[2])
for vid in sys.argv[3:]:
    try:
        d0, r0 = leer(origen / vid)
        carpeta = next(c for c in bucles.iterdir() if re.fullmatch(re.escape(vid) + r'_\d+s', c.name))
        d1, r1 = leer(carpeta)
    except Exception as e:
        print(f'\n### {vid}: ERROR {e!r}'); continue
    print(f'\n### {vid}:  original {d0:g} s  ->  {carpeta.name} {d1:g} s   '
          f'(calidades {len(r0)} -> {len(r1)})')
    print(f'   {"calidad":8s}{"resolución":>12s}{"declarado":>11s}{"real orig":>11s}{"real bucle":>11s}'
          f'{"seg orig":>10s}{"seg bucle":>10s}{"n.º seg":>10s}   continuidad del bucle')
    for i, (a, b) in enumerate(zip(r0, r1)):
        aviso = '' if (a['res'] == b['res'] and a['bw'] == b['bw']) else '  <-- DIFERENTE'
        print(f'   {i:<8d}{b["res"]:>12s}{b["bw"]:>8.0f} kb{a["real"]:>8.0f} kb{b["real"]:>8.0f} kb'
              f'{a["seg"]:>8.2f} s{b["seg"]:>8.2f} s{a["nseg"]:>4d}->{b["nseg"]:<4d}  {continuidad(b)}{aviso}')
