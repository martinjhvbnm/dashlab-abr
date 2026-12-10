/*
 * config.js
 * Configuración de la encuesta: URL de Google Apps Script donde se guardan las respuestas
 * (vacía = modo de prueba, no se envía nada), tiempo mínimo de observación y clips de cada parte.
 * Los nombres v01-v10 no revelan el algoritmo; la relación está en clave_clips.csv, que no se publica.
 */
window.ENCUESTA = {
  endpoint: "",
  minSegundos: 60,          // tiempo mínimo de observación antes de poder continuar
  experimentos: [
    { id: "almacenado", titulo: "Parte 1 de 2",
      clips: ["v01", "v02", "v03", "v04", "v05"] },
    { id: "en_vivo", titulo: "Parte 2 de 2",
      clips: ["v06", "v07", "v08", "v09", "v10"] }
  ],
  carpetaVideos: "videos/"
};
