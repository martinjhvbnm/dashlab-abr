# 01 · Codificación de los videos (sección 4.1)

| Archivo | Uso |
|---|---|
| `escalera_bitrate/01_escalera_bitrate_y_dash.ipynb` | Notebook de Google Colab: análisis por título con viser (VMAF y envolvente convexa), selección de la escalera, codificación H.264 con GoP fijo y empaquetado DASH. Secciones 4.1.2–4.1.3. |
| `escalera_bitrate/generar_figuras_escalera.py` | Figuras de la escalera: puntos de prueba, envolvente convexa y escalones elegidos, a partir de los JSON del notebook. |
| `escalera_bitrate/generar_mosaico_frames.py` | Mosaicos con el mismo cuadro de cada escalón, completo y ampliado, para comparar visualmente las resoluciones. |
| `run_dct_ladder.py` | Escalera por complejidad espacio-temporal (energía DCT), sección 4.1.4. |
| `bucle_dash_ffmpeg.py` | Extiende un video DASH ya codificado a 60 s repitiendo sus representaciones en bucle, sin recodificar. |
| `verificar_bucles.py` | Compara el video original y el extendido: resolución, bitrate declarado y real, duración de segmento y continuidad. |

Requisitos: FFmpeg en el PATH; Python 3 con `numpy`, `scipy` y `matplotlib`. El notebook instala viser y FFmpeg con libvmaf en Colab.
