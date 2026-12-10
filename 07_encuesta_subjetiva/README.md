# 07 · Encuesta subjetiva de calidad de video

Página web estática para la evaluación subjetiva con la traza crítica (traza baja). En cada
parte el participante ve un mosaico con los 5 algoritmos (BOLA, Throughput, Pensieve, Comyco
y Sin ABR) y califica cada video con la escala ACR de 5 niveles (ITU-T P.910 / P.913).

| Archivo | Contenido |
|---|---|
| `index.html` | Encuesta: consentimiento, datos generales, parte 1 (almacenado) y parte 2 (en vivo) |
| `config.js` | URL de Google Apps Script, tiempo mínimo de observación y clips de cada parte |
| `apps_script.gs` | Guarda las respuestas en Google Sheets (pestañas *Participantes* y *Calificaciones*) |

Los clips `videos/v01.mp4 … v10.mp4` se generan con `06_evaluacion/reconstruir_clips.py`
y no se incluyen en este repositorio. La relación entre cada clip y su algoritmo
(`clave_clips.csv`) tampoco se publica.

## Características

- Participación anónima: identificador aleatorio, sin nombres ni correos.
- Videos etiquetados A–E en orden aleatorio para cada participante.
- Los videos se descargan completos antes de reproducirse, por lo que la conexión del
  participante no añade interrupciones; la parte 2 se descarga mientras se califica la parte 1.
- No se puede continuar sin calificar los 5 videos y sin observarlos al menos una duración completa.
- Se registran el perfil, la pantalla y el navegador, el orden mostrado, las calificaciones,
  los cambios de calificación, las ampliaciones y el tiempo por parte.

## Puesta en marcha

1. Crear una hoja de cálculo de Google → Extensiones → Apps Script → pegar `apps_script.gs`.
2. Implementar → Nueva implementación → Aplicación web (ejecutar como: yo; acceso: cualquier usuario).
3. Copiar la URL terminada en `/exec` en `endpoint` de `config.js`.
4. Copiar los 10 clips en `videos/` y publicar `index.html`, `config.js` y `videos/` con GitHub Pages.
