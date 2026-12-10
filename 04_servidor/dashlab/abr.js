/*
 * abr.js
 * Registro de los algoritmos ABR de DASHLab (BOLA, Throughput, Pensieve, Comyco y Sin ABR).
 * Para Pensieve y Comyco envía al servidor de inferencia las medidas sin normalizar;
 * la normalización al formato de Pensieve se hace en abr_server.py.
 */
const API_URL = 'http://10.10.10.1:8000';
const S_LEN = 8; // longitud de historiales que espera la red

const abrState = { thr_hist: [], dl_hist: [], handler: null, player: null, busy: false };

function resetAbrState() {
  abrState.thr_hist = [];
  abrState.dl_hist = [];
  abrState.busy = false;
}

// Quita el listener de Pensieve/Comyco para que no sigan actuando al cambiar de algoritmo
function detachIA() {
  if (abrState.handler && abrState.player) {
    try { abrState.player.off(dashjs.MediaPlayer.events.FRAGMENT_LOADING_COMPLETED, abrState.handler); } catch (_) {}
  }
  abrState.handler = null;
  abrState.player = null;
}

function pushHist(arr, v) { arr.push(v); if (arr.length > S_LEN) arr.shift(); }

// Medición del segmento recién descargado (dash.js v4: e.request es un FragmentRequest)
function medirSegmento(req) {
  if (!req) return null;
  const t0 = req.requestStartDate ? new Date(req.requestStartDate).getTime() : 0;
  const t1 = req.requestEndDate ? new Date(req.requestEndDate).getTime() : 0;
  let ms = t1 - t0;
  let bytes = req.bytesLoaded || req.bytesTotal || 0;
  if ((!bytes || ms <= 0) && Array.isArray(req.trace)) {      // respaldo con la traza
    bytes = 0; ms = 0;
    for (const it of req.trace) { if (typeof it.d === 'number') ms += it.d; if (Array.isArray(it.b)) bytes += it.b.reduce((a, b) => a + b, 0); }
  }
  if (bytes <= 0 || ms <= 0) return null;
  return { bytes, ms };
}

async function decidirCalidadIA(endpoint, player, req) {
  let ladder;
  try { ladder = (player.getBitrateInfoListFor('video') || []).map(b => b.bitrate); } catch (_) { return; }
  if (!ladder.length) return;

  // El historial solo se actualiza con segmentos nuevos de video (no inits ni duplicados)
  const m = medirSegmento(req);
  if (m) {
    pushHist(abrState.thr_hist, (m.bytes * 8) / (m.ms / 1000)); // bps
    pushHist(abrState.dl_hist, m.ms / 1000);                     // s
  }

  const video = document.getElementById('video');
  const segDur = (req && req.duration) || 4;
  const buffer = player.getBufferLength('video') || 0;
  const lastQ = (req && Number.isFinite(req.quality)) ? req.quality : (player.getQualityFor('video') || 0);
  const remainingS = video && isFinite(video.duration) ? Math.max(video.duration - video.currentTime - buffer, 0) : 0;

  if (abrState.busy) return;  // no apilar peticiones si el servidor ABR va lento
  abrState.busy = true;
  try {
    const r = await fetch(`${API_URL}/${endpoint}`, {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        buffer_s: buffer,
        last_quality: lastQ,
        bitrates_bps: ladder,
        throughput_hist_bps: abrState.thr_hist,
        download_hist_s: abrState.dl_hist,
        segment_duration_s: segDur,
        remaining_chunks: Math.ceil(remainingS / segDur)
      })
    });
    const data = await r.json();
    if (Number.isInteger(data.quality)) {
      const q = Math.max(0, Math.min(data.quality, ladder.length - 1));
      if (q !== player.getQualityFor('video')) player.setQualityFor('video', q);
    }
  } catch (e) {
    console.error(`Error ABR (${endpoint}):`, e);
  } finally {
    abrState.busy = false;
  }
}

function suscribirEventoIA(endpoint, player) {
  detachIA();
  resetAbrState();
  player.updateSettings({ streaming: { abr: { autoSwitchBitrate: { video: false } } } });
  const handler = (e) => {
    const req = e.request || {};
    const tipo = e.mediaType || req.mediaType;
    if (tipo !== 'video' || req.type === 'InitializationSegment') return;
    decidirCalidadIA(endpoint, player, req);
  };
  player.on(dashjs.MediaPlayer.events.FRAGMENT_LOADING_COMPLETED, handler);
  abrState.handler = handler;
  abrState.player = player;
  // Primera decisión: Pensieve arranca en la calidad más baja; dash.js ya pidió el primer segmento
}

function aplicarNativo(p, strategy) {
  detachIA();
  resetAbrState();
  p.updateSettings({ streaming: { abr: { ABRStrategy: strategy, autoSwitchBitrate: { video: true } } } });
}

window.ABR_ALGORITHMS = [
  { id: 'bola', name: 'BOLA', status: 'ready', desc: 'Basado en búfer (dash.js nativo).',
    apply(p) { aplicarNativo(p, 'abrBola'); } },
  { id: 'throughput', name: 'Throughput', status: 'ready', desc: 'Basado en ancho de banda (ThroughputRule).',
    apply(p) { aplicarNativo(p, 'abrThroughput'); } },
  { id: 'fixed', name: 'Sin ABR', status: 'ready', desc: 'Calidad fija (sin adaptación).',
    apply(p) { detachIA(); resetAbrState(); p.updateSettings({ streaming: { abr: { autoSwitchBitrate: { video: false } } } }); } },
  { id: 'pensieve', name: 'Pensieve', status: 'ready', desc: 'Reinforcement Learning (PPO).',
    apply(p) { suscribirEventoIA('predict-pensieve', p); } },
  { id: 'comyco', name: 'Comyco', status: 'ready', desc: 'Imitation Learning.',
    apply(p) { suscribirEventoIA('predict-comyco', p); } }
];
