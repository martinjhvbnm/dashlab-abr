# 01 · Codificación de los videos (sección 4.1)

| Archivo | Uso |
|---|---|
| `bucle_dash_ffmpeg.py` | Extiende un video DASH ya codificado a 60 s repitiendo sus representaciones en bucle, sin recodificar (copia directa del flujo). |
| `verificar_bucles.py` | Compara el video original y el extendido: resolución, bitrate declarado y real, duración de segmento y continuidad. |

Pendiente de añadir:
- `vmaf_convex_hull.ipynb`: notebook de Google Colab con la escalera por envolvente convexa (VMAF + viser), sección 4.1.2–4.1.3.
- `run_dct_ladder.py`: escalera por complejidad espacio-temporal (energía DCT), sección 4.1.4.
