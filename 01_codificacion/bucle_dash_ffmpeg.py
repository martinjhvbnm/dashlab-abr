#!/usr/bin/env python3
"""
bucle_dash_ffmpeg.py
====================

Extiende videos DASH cortos a una duración objetivo repitiendo sus representaciones
en bucle, sin recodificar, y conserva la escalera de calidades y el bitrate declarado.

Uso
---
    python bucle_dash_ffmpeg.py <carpeta_videos> <carpeta_salida> 60 akiyo FourPeople noticiass ...

Por cada video se crea <carpeta_salida>/<video>_60s/ y al final se imprimen las
entradas para videos.json de DASHLab.
"""
import sys, re, math, json, shutil, subprocess, tempfile, xml.etree.ElementTree as ET
from pathlib import Path

NS = 'urn:mpeg:dash:schema:mpd:2011'; N = {'m': NS}


# --------------------------------------------------------------------------
# Lectura del MPD
# --------------------------------------------------------------------------
def plantilla(p, rep, num=None, t=None):
    """Sustituye los identificadores de una plantilla DASH ($RepresentationID$, $Number$, $Time$)."""
    p = p.replace('$RepresentationID$', rep.get('id')).replace('$Bandwidth$', rep.get('bandwidth', ''))
    if num is not None:
        p = re.sub(r'\$Number(%0\d+d)?\$', lambda m: (m.group(1) % num) if m.group(1) else str(num), p)
    if t is not None:
        p = re.sub(r'\$Time(%0\d+d)?\$', lambda m: (m.group(1) % t) if m.group(1) else str(t), p)
    return p


def segmentos(tpl, rep):
    """Devuelve los segmentos de una representación y la duración de segmento en segundos."""
    num = int(tpl.get('startNumber', 1)); t = 0; lista = []; dur0 = None
    for s in tpl.find('m:SegmentTimeline', N).findall('m:S', N):
        if s.get('t') is not None:
            t = int(s.get('t'))
        d = int(s.get('d')); dur0 = dur0 or d
        for _ in range(int(s.get('r', 0)) + 1):
            lista.append(plantilla(tpl.get('media'), rep, num, t)); num += 1; t += d
    return lista, dur0 / float(tpl.get('timescale', 1))


# --------------------------------------------------------------------------
# Generación del video en bucle
# --------------------------------------------------------------------------
def hacer_bucle(origen, salida, vid, dur):
    """Repite cada calidad hasta la duración pedida y la reempaqueta en un nuevo MPD."""
    src = origen / vid
    raiz = ET.parse(src / 'manifest.mpd').getroot()
    m = re.match(r'PT(?:(\d+)H)?(?:(\d+)M)?(?:([\d.]+)S)?', raiz.get('mediaPresentationDuration', ''))
    dur_orig = sum(float(x or 0) * k for x, k in zip(m.groups(), (3600, 60, 1)))
    vueltas = max(1, math.ceil(dur / dur_orig - 0.01))     # vueltas necesarias (la última se recorta si sobra)
    nuevo = f'{vid}_{int(dur)}s'
    dst = salida / nuevo
    shutil.rmtree(dst, ignore_errors=True); dst.mkdir(parents=True)

    reps = []
    for aset in raiz.iter('{%s}AdaptationSet' % NS):
        tpl_a = aset.find('m:SegmentTemplate', N)
        for rep in aset.findall('m:Representation', N):
            tpl = rep.find('m:SegmentTemplate', N)
            reps.append((rep, tpl if tpl is not None else tpl_a))

    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp); entradas = []
        for i, (rep, tpl) in enumerate(reps):
            segs, segdur = segmentos(tpl, rep)
            unido = tmp / f'rep{i}.mp4'
            with open(unido, 'wb') as o:
                for f in [plantilla(tpl.get('initialization'), rep)] + segs:
                    o.write((src / f).read_bytes())
            bucle = tmp / f'bucle{i}.mp4'
            corte = []
            if vueltas * dur_orig > dur + 0.5:          # sobra parte de la última vuelta (p. ej. 40 s -> 60 s, 120 s -> 60 s)
                r = subprocess.run(['ffprobe', '-v', 'error', '-select_streams', 'v:0', '-show_entries',
                                    'stream=r_frame_rate', '-of', 'csv=p=0', str(unido)],
                                   capture_output=True, text=True, check=True).stdout.strip().split('\n')[0]
                num, den = (r.split('/') + ['1'])[:2]
                corte = ['-frames:v', str(round(dur * float(num) / float(den)))]   # corte exacto por n.º de fotogramas
            subprocess.run(['ffmpeg', '-v', 'error', '-y', '-stream_loop', str(vueltas - 1), '-i', str(unido),
                            *corte, '-map', '0:v:0', '-c', 'copy', str(bucle)], check=True)
            entradas.append(bucle)

        # Cada calidad se empaqueta por separado (ffmpeg no admite relaciones de aspecto
        # distintas en un mismo AdaptationSet) y luego une las calidades en un solo MPD.
        bloques = []; durs = []; maxseg = []
        for i, e in enumerate(entradas):
            mpd_i = dst / f'_rep{i}.mpd'
            subprocess.run(['ffmpeg', '-v', 'error', '-y', '-i', str(Path(e).resolve()), '-map', '0:v:0', '-c', 'copy',
                            '-f', 'dash', '-seg_duration', f'{segdur:g}', '-use_template', '1', '-use_timeline', '1',
                            '-init_seg_name', f'init-{i}.m4s', '-media_seg_name', f'chunk-{i}-$Number%05d$.m4s',
                            mpd_i.name], check=True, cwd=dst)   # cwd: en Windows ffmpeg escribe los segmentos en la carpeta actual
            t = mpd_i.read_text(encoding='utf-8')
            if i == 0:
                base = t
            rep_txt = re.search(r'<Representation\b.*?</Representation>', t, re.S).group(0)
            rep_txt = re.sub(r'<Representation id="[^"]*"', f'<Representation id="{i}"', rep_txt, count=1)
            bloques.append(rep_txt)
            durs.append(re.search(r'mediaPresentationDuration="([^"]*)"', t).group(1))
            maxseg.append(re.search(r'maxSegmentDuration="([^"]*)"', t).group(1))
            mpd_i.unlink()
            if not list(dst.glob(f'chunk-{i}-*.m4s')):
                raise RuntimeError(f'ffmpeg no generó segmentos para la calidad {i}')

    def seg(d):
        """Convierte una duración ISO 8601 a segundos."""
        m = re.match(r'PT(?:(\d+)H)?(?:(\d+)M)?(?:([\d.]+)S)?', d)
        return sum(float(x or 0) * k for x, k in zip(m.groups(), (3600, 60, 1)))
    txt = re.sub(r'<Representation\b.*?</Representation>', lambda m: '\n\t\t\t'.join(bloques), base, count=1, flags=re.S)
    txt = re.sub(r'mediaPresentationDuration="[^"]*"', f'mediaPresentationDuration="{max(durs, key=seg)}"', txt)
    txt = re.sub(r'maxSegmentDuration="[^"]*"', f'maxSegmentDuration="{max(maxseg, key=seg)}"', txt)
    txt = re.sub(r'(<AdaptationSet\b[^>]*?) (?:maxWidth|maxHeight|par)="[^"]*"', r'\1', txt)
    txt = re.sub(r'(<AdaptationSet\b[^>]*?) (?:maxWidth|maxHeight|par)="[^"]*"', r'\1', txt)
    txt = re.sub(r'(<AdaptationSet\b[^>]*?) (?:maxWidth|maxHeight|par)="[^"]*"', r'\1', txt)
    txt = txt.replace(' bitstreamSwitching="true"', '')

    # Se conserva el bitrate declarado original de cada calidad
    def fijar(m):
        """Restituye en la etiqueta Representation el bandwidth original."""
        bw = reps[int(m.group(1))][0].get('bandwidth'); tag = m.group(0)
        if 'bandwidth=' in tag:
            return re.sub(r'bandwidth="\d+"', f'bandwidth="{bw}"', tag)
        return tag.replace('<Representation ', f'<Representation bandwidth="{bw}" ', 1)
    txt = re.sub(r'<Representation id="(\d+)"[^>]*>', fijar, txt)
    mpd = dst / 'manifest.mpd'
    mpd.write_text(txt, encoding='utf-8')

    n_seg = len(list(dst.glob('chunk-0-*.m4s')))
    dur_final = dur if vueltas * dur_orig > dur + 0.5 else vueltas * dur_orig
    print(f'OK    {nuevo}: {len(reps)} calidades, original {dur_orig:g} s -> {dur_final:g} s, '
          f'{n_seg} segmentos por calidad')
    return {'id': nuevo, 'name': f'{vid} (bucle {int(dur)} s)', 'mpd': f'videos/{nuevo}/manifest.mpd'}


# --------------------------------------------------------------------------
# Programa principal
# --------------------------------------------------------------------------
if __name__ == '__main__':
    origen, salida, dur = Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve(), float(sys.argv[3])
    entradas_json = []
    for vid in sys.argv[4:]:
        try:
            entradas_json.append(hacer_bucle(origen, salida, vid, dur))
        except Exception as e:
            print(f'ERROR {vid}: {e!r}')
    print('\nLíneas para añadir a videos.json (antes del "]" final, separadas por comas):')
    print(',\n'.join('  ' + json.dumps(v, ensure_ascii=False) for v in entradas_json))
