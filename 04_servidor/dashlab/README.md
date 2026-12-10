# DASHLab (aplicación web de reproducción)

| Archivo | Contenido |
|---|---|
| `index.html`, `styles.css` | Interfaz: selección de video y algoritmo, reproductor, métricas y gráficas en vivo |
| `app.js` | Control del reproductor dash.js, registro de métricas y eventos, exportación del JSON de cada sesión y modo automático (`?auto=1`) |
| `abr.js` | Registro de los algoritmos ABR; conecta Pensieve y Comyco con el servidor de inferencia |
| `videos.json` | Lista de videos disponibles y ruta de su MPD |
| `vendor/` | dash.js 4.7.4 (BSD-3-Clause) y Chart.js (MIT), servidos localmente |

En la Raspberry servidor todo el contenido de `04_servidor/` (incluida esta carpeta y `models/`)
se coloca en `~/dashlab/`, junto a la carpeta `videos/` con los videos DASH.
