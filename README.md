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
| `01_codificacion/` | Extensión de los videos DASH a 60 s en bucle sin recodificar (`bucle_dash_ffmpeg.py`) y verificación de las representaciones (`verificar_bucles.py`) | 4.1 |
| `02_medicion_youtube/` | Análisis de las capturas de Wireshark para calcular el throughput activo de YouTube | 4.2.3 |
| `03_red_emulada/` | Programa de NS-3 (`dash.cc`), script de arranque de la Raspberry (`dashlab-ns3`), escalado de trazas y traza HSDPA original | 4.2.2 y 4.2.4 |
| `04_servidor/` | Servidor HTTP sin caché, servidor de inferencia (FastAPI + PyTorch) y aplicación web DASHLab | 4.2.5 y 4.2.6 |
| `05_automatizacion/` | Scripts que ejecutan las campañas de forma desatendida (Sintel y videos de contenido) | 4.2.7 |
| `06_evaluacion/` | Cálculo del MOS con ITU-T P.1203 (modo 0) y de las métricas complementarias; gráficas y tablas | 4.4 y 5 |

## Requisitos

- **Red emulada:** Raspberry Pi OS, NS-3.48 con el módulo `fd-net-device`, `ethtool`.
- **Servidor:** Python 3 con `fastapi`, `uvicorn`, `torch` y `numpy`.
- **Cliente:** Python 3.11 con `playwright` (`python -m playwright install chromium`), Google Chrome.
- **Evaluación:** Python 3 con `itu-p1203`, `pandas`, `numpy`, `matplotlib`.
- **Codificación:** FFmpeg en el PATH.

## Uso resumido

1. **Trazas.** Generar las tres trazas a partir de la HSDPA:
   ```
   python escalar_traza.py trazas/hsdpa.txt --media 2.72  -o trazas/traza_baja.txt
   python escalar_traza.py trazas/hsdpa.txt --media 5.43  -o trazas/traza_media.txt
   python escalar_traza.py trazas/hsdpa.txt --media 10.86 -o trazas/traza_alta.txt
   ```
2. **Red emulada.** Copiar `dash.cc` a `scratch/` de NS-3 y compilar. Instalar `dashlab-ns3`
   en `/usr/local/bin/` (requiere sudo; valida sus parámetros antes de ejecutarse).
3. **Servidor.** En la Raspberry servidor: `./start_all.sh` (levanta los puertos 8080 y 8000).
4. **Pruebas.** En el cliente, editar `NS3_SSH` con el usuario e IP de la Raspberry de NS-3
   (autenticación por clave pública) y ejecutar, por ejemplo:
   ```
   python orquestador_contenido.py --runs 30 --videos noticiass_60s deportes_60s ducks_60s animation_3dbf_40s_60s
   ```
5. **Evaluación.**
   ```
   python evaluacion_objetiva.py experimentos_contenido -o resultados_contenido --videos <carpeta_manifiestos> --solo-videos ...
   ```

## Créditos

- Traza HSDPA: H. Riiser et al., *Commute path bandwidth traces from 3G networks*, MMSys 2013.
- Videos: YouTube-UGC (Google) y colección de secuencias de Xiph.org.
- Reproductor: dash.js (DASH Industry Forum).
- Modelos de Pensieve y Comyco: implementación pública basada en Pensieve-PPO.
