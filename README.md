# DASHLab: estudio comparativo de algoritmos ABR sobre MPEG-DASH

Código del trabajo de titulación *"Estudio comparativo de algoritmos ABR para MPEG-DASH"*
(Ingeniería en Telecomunicaciones, Universidad de Cuenca).

Autores: Mauro Martín Bravo Pintado y Marcos Josué Román Idrovo.

El repositorio reúne todo lo necesario para reproducir el banco de pruebas: la preparación
de los videos, la red emulada con NS-3, el servidor de contenidos e inferencia, la aplicación
de reproducción DASHLab, la automatización de las pruebas y la evaluación con ITU-T P.1203.

## Banco de pruebas

| Equipo | Función | Dirección |
|---|---|---|
| Raspberry Pi 3 (servidor) | Servidor HTTP de videos (puerto 8080) y servidor de inferencia ABR (puerto 8000) | 10.10.10.1 |
| Raspberry Pi 3 (red emulada) | NS-3.48 en tiempo real con EmuFdNetDevice; eth0 hacia el servidor, eth1 (adaptador USB) hacia el cliente | — |
| Ordenador cliente | Windows y Google Chrome; ejecuta DASHLab y el script de automatización | 10.10.20.1 |

## Estructura

| Carpeta | Contenido | Sección de la tesis |
|---|---|---|
| `01_codificacion/` | Escalera de bitrate por título (notebook de Colab con viser y VMAF) y por complejidad DCT, figuras y mosaicos de la escalera, extensión de los videos DASH a 60 s en bucle y verificación de las representaciones | 4.1 |
| `02_medicion_youtube/` | Análisis de las capturas de Wireshark para calcular el throughput activo de YouTube | 4.2.3 |
| `03_red_emulada/` | Programa de NS-3 (`dash.cc`), arranque automático (`dashlab-ns3`) y manual (`start_ns3.sh`), escalado de trazas y trazas HSDPA (original, baja, media y alta) | 4.2.2 y 4.2.4 |
| `04_servidor/` | Servidor HTTP sin caché, servidor de inferencia (FastAPI + PyTorch) con los modelos de Pensieve y Comyco, scripts de configuración y arranque, y aplicación web DASHLab | 4.2.5 y 4.2.6 |
| `05_automatizacion/` | Script que ejecuta de forma desatendida la campaña de los cinco videos de contenido | 4.2.7 |
| `06_evaluacion/` | Cálculo del MOS con ITU-T P.1203 (modo 0) y de las métricas complementarias; gráficas y tablas. Reconstrucción de los clips de la encuesta (`reconstruir_clips.py`). En `datos/` están las métricas de las 2250 pruebas | 4.4 y 5 |
| `07_encuesta_subjetiva/` | Encuesta web de calidad percibida (mosaico de 5 algoritmos, escala ACR) y registro de respuestas en Google Sheets | 4.5 |

## Requisitos

- **Red emulada:** Raspberry Pi OS, NS-3.48 con el módulo `fd-net-device`, `ethtool`.
- **Servidor:** Python 3 con `fastapi`, `uvicorn`, `torch` y `numpy`.
- **Cliente:** Python 3.11 con `playwright` (`python -m playwright install chromium`), Google Chrome.
- **Evaluación:** Python 3.11 con `itu-p1203`, `pandas`, `numpy`, `scipy`, `matplotlib` y `seaborn`.
- **Codificación y clips:** FFmpeg en el PATH; Python 3 con `numpy`, `scipy`, `matplotlib` y `pillow`; Google Colab para el notebook de la escalera.

## Uso resumido

1. **Trazas.** Las tres trazas ya están en `03_red_emulada/trazas/`; se generaron a partir de la HSDPA con:
   ```
   python escalar_traza.py trazas/hsdpa.txt --media 2.72  -o trazas/traza_baja.txt
   python escalar_traza.py trazas/hsdpa.txt --media 5.43  -o trazas/traza_media.txt
   python escalar_traza.py trazas/hsdpa.txt --media 10.86 -o trazas/traza_alta.txt
   ```
2. **Red emulada.** Copiar `dash.cc` a `scratch/` de NS-3 y compilar. Instalar `dashlab-ns3`
   en `/usr/local/bin/` (requiere sudo; valida sus parámetros antes de ejecutarse).
3. **Servidor.** Copiar el contenido de `04_servidor/` en `~/dashlab/` de la Raspberry servidor, configurar la red con
   `./configurar_servidor_dash.sh` y arrancar con `./start_all.sh` (puertos 8080 y 8000).
4. **Pruebas.** En el cliente, editar `NS3_SSH` con el usuario e IP de la Raspberry de NS-3
   (autenticación por clave pública) y ejecutar, por ejemplo:
   ```
   python orquestador_contenido.py --runs 30 --videos ducks_60s animation_3dbf_40s_60s entrevista_60s noticiass_60s deportes_60s
   ```
5. **Evaluación.**
   ```
   python evaluacion_objetiva.py experimentos_contenido -o resultados_contenido --videos <carpeta_manifiestos> --solo-videos ...
   ```
   Las tablas y figuras del capítulo 5 se pueden rehacer sin repetir las pruebas, a partir de las
   métricas ya calculadas:
   ```
   python evaluacion_objetiva.py --desde-csv datos/metricas_por_experimento.csv -o resultados
   ```
6. **Encuesta subjetiva.** Con las corridas de la traza baja en `corridas/`, los videos DASH en `videos/`
   y el CSV de la evaluación en `resultados_objetivos/`:
   ```
   python reconstruir_clips.py
   ```
   Los 10 clips resultantes se copian en `07_encuesta_subjetiva/videos/`.

## Créditos

- Traza HSDPA: H. Riiser et al., *Commute path bandwidth traces from 3G networks*, MMSys 2013.
- Videos: YouTube-UGC (Google) y colección de secuencias de Xiph.org.
- Reproductor: dash.js (DASH Industry Forum); gráficas: Chart.js.
- Modelos de Pensieve y Comyco: implementación pública basada en Pensieve-PPO.
