/*
 * apps_script.gs
 * Recibe las respuestas de la encuesta y las guarda en la hoja de cálculo: pestaña
 * "Participantes" (una fila por persona) y "Calificaciones" (una fila por video calificado).
 * Se publica como aplicación web (ejecutar como: yo; acceso: cualquier usuario).
 */
function doPost(e) {
  var lock = LockService.getScriptLock();
  lock.waitLock(20000);
  try {
    var r = JSON.parse(e.postData.contents);
    var ss = SpreadsheetApp.getActiveSpreadsheet();
    var hp = hoja(ss, "Participantes", ["recibido", "participante", "inicio", "fin", "edad", "rol", "carrera", "ciclo",
      "frecuencia_streaming", "lentes", "pantalla", "ventana", "dpr", "tactil", "navegador", "comentario", "json"]);
    var hc = hoja(ss, "Calificaciones", ["participante", "experimento", "letra", "posicion", "clip", "estrellas",
      "cambios_de_calificacion", "ampliaciones", "segundos_en_parte"]);
    var p = r.perfil || {}, d = r.dispositivo || {};
    hp.appendRow([new Date(), r.participante, r.inicio, r.fin, p.edad, p.rol, p.carrera, p.ciclo, p.frecuencia_streaming,
      p.lentes, d.pantalla, d.ventana, d.dpr, d.tactil, d.navegador, r.comentario, JSON.stringify(r)]);
    (r.experimentos || []).forEach(function (x) {
      (x.orden || []).forEach(function (o, i) {
        hc.appendRow([r.participante, x.id, o.letra, i + 1, o.clip, x.calificaciones[o.clip],
          (x.cambios_de_calificacion || {})[o.clip] || 0, (x.ampliaciones || {})[o.clip] || 0, x.segundos]);
      });
    });
    return ContentService.createTextOutput(JSON.stringify({ ok: true })).setMimeType(ContentService.MimeType.JSON);
  } catch (err) {
    return ContentService.createTextOutput(JSON.stringify({ ok: false, error: String(err) })).setMimeType(ContentService.MimeType.JSON);
  } finally {
    lock.releaseLock();
  }
}
function hoja(ss, nombre, cab) {
  var h = ss.getSheetByName(nombre);
  if (!h) { h = ss.insertSheet(nombre); h.appendRow(cab); h.setFrozenRows(1); }
  return h;
}

function doGet() {
  return ContentService.createTextOutput("Encuesta ABR: servicio activo");
}
