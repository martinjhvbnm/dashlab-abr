/*
 * app.js
 * Controla el reproductor dash.js de DASHLab: carga del video, selección del algoritmo ABR,
 * registro de métricas y eventos, gráficas en vivo y exportación del JSON de cada sesión.
 * Con ?auto=1 en la URL funciona en modo automático para las pruebas desatendidas.
 */
(() => {
  const $ = s => document.querySelector(s);
  const E = dashjs.MediaPlayer.events;
  const video = $('#video');
  const st = { player: null, abr: 'bola', url: '', videoId: '', stalls: 0, stallTime: 0, stallAt: 0, switches: 0, played: 0,
               loaded: false, started: false, running: false, t0: Date.now(), samples: [], events: [] };
  const fmt = s => isFinite(s) ? `${Math.floor(s / 60)}:${String(Math.floor(s % 60)).padStart(2, '0')}` : '0:00';
  const now = () => (Date.now() - st.t0) / 1000;
  const abrName = () => ABR_ALGORITHMS.find(a => a.id === st.abr).name;

  let isRecovering = false;
  let lastErrorTime = 0;
  let savedTime = 0;
  let recoveryTimeout = null;

  function log(msg) {
    st.events.push({ t_s: +now().toFixed(2), video_time_s: +video.currentTime.toFixed(2), event: msg });
    const ol = $('#log');
    if (ol.firstElementChild?.classList.contains('muted')) ol.innerHTML = '';
    const li = document.createElement('li');
    li.innerHTML = `<time>${fmt(video.currentTime)}</time>${msg}`;
    ol.prepend(li);
  }

  Chart.defaults.color = '#8c86b8'; Chart.defaults.borderColor = '#2e286066'; Chart.defaults.animation = false;
  const mk = (id, color, stepped) => new Chart($(id), { type: 'line',
    data: { labels: [], datasets: [{ data: [], borderColor: color, backgroundColor: color + '33', fill: true, borderWidth: 2, pointRadius: 0, tension: 0, stepped }] },
    options: { maintainAspectRatio: false, plugins: { legend: { display: false } },
      scales: { x: { ticks: { maxTicksLimit: 6, callback(v) { return fmt(+this.getLabelForValue(v)); } } }, y: { beginAtZero: true, ticks: { precision: 0 } } } } });
  const charts = { bitrate: mk('#cBitrate', '#8b6cff', true), thr: mk('#cThr', '#4cc9ff', false), buf: mk('#cBuf', '#5ef2c0', false), q: mk('#cQ', '#ff9ad5', true) };
  const pushChart = (t, v) => Object.entries(v).forEach(([k, y]) => {
    const c = charts[k]; c.data.labels.push(t); c.data.datasets[0].data.push(y);
    if (c.data.labels.length > 240) { c.data.labels.shift(); c.data.datasets[0].data.shift(); }
    c.update('none');
  });
  const clearCharts = () => Object.values(charts).forEach(c => { c.data.labels = []; c.data.datasets[0].data = []; c.update('none'); });

  function renderAlgos() {
    $('#algos').innerHTML = ABR_ALGORITHMS.map(a => `
      <label class="algo ${a.status}">
        <input type="radio" name="abr" value="${a.id}" ${a.id === st.abr ? 'checked' : ''} ${a.status !== 'ready' ? 'disabled' : ''}>
        <span><b>${a.name}</b><small>${a.desc}</small></span>
        ${a.status === 'pending' ? '<em>Pendiente</em>' : ''}
      </label>`).join('');
    document.querySelectorAll('input[name=abr]').forEach(r => r.onchange = () => selectAbr(r.value));
  }
  function selectAbr(id) {
    const algo = ABR_ALGORITHMS.find(a => a.id === id);
    try { if (st.player) algo.apply(st.player); st.abr = id; $('#sAbr').textContent = algo.name; $('#fixedBox').hidden = id !== 'fixed'; applyFixed(); log(`Algoritmo ABR: ${algo.name}`); }
    catch (e) { log(e.message); }
  }

  function applyFixed() {
    if (st.abr !== 'fixed' || !st.player || !st.loaded) return;
    st.player.setQualityFor('video', +$('#fixedQ').value);
    log(`Calidad fija: nivel ${$('#fixedQ').value}`);
  }
  // Recuerda la calidad elegida para la siguiente carga del video
  $('#fixedQ').onchange = () => { st.fixedQ = +$('#fixedQ').value; applyFixed(); };

  fetch('videos.json').then(r => r.json()).then(list => {
    const sel = $('#videoSel'), custom = sel.querySelector('[value=custom]');
    list.forEach(v => { const o = new Option(v.name, v.mpd); o.dataset.id = v.id; sel.insertBefore(o, custom); });
  }).catch(() => log('No se pudo leer videos.json'));

  // Recuperación ante errores de reproducción
  function setupPlayer(url, startTime = 0) {
    if (st.player) {
        try { st.player.reset(); } catch(e){}
        st.player = null;
    }

    // Se reinicia el elemento de video para limpiar el error del navegador
    video.pause();
    video.removeAttribute('src');
    video.load();

    setTimeout(() => {
        st.player = dashjs.MediaPlayer().create();

        // Cada petición lleva una marca única para que el navegador nunca use su caché
        st.player.extend('RequestModifier', function () {
          return { modifyRequestURL: u => u + (u.includes('?') ? '&' : '?') + 'nc=' + Date.now() };
        }, true);

        st.player.updateSettings({
            streaming: {
                retryAttempts: { 'MPD': 100, 'MediaSegment': 100, 'XLinkExpansion': 100, 'BitstreamSwitchingSegment': 100 },
                retryIntervals: { 'MPD': 3000, 'MediaSegment': 3000, 'XLinkExpansion': 3000, 'BitstreamSwitchingSegment': 3000 },
                fragmentRequestTimeout: 120000, // 2 minutos de paciencia
                manifestRequestTimeout: 120000
            }
        });

        ABR_ALGORITHMS.find(a => a.id === st.abr).apply(st.player);
        st.player.initialize(video, url, false);

        st.player.on(E.STREAM_INITIALIZED, () => {
            setStatus('ok', 'Video listo');
            $('#empty').hidden = true;
            st.loaded = true;

            if (isRecovering) {
                log(`¡RED RECUPERADA! Reanudando video en el segundo ${startTime.toFixed(1)}...`);
                video.currentTime = startTime;
                isRecovering = false;
                if (recoveryTimeout) clearTimeout(recoveryTimeout);
                video.play().catch(e => log('Haz clic en Play para reanudar.'));
            } else {
                log('Video cargado');
            }

            const l = st.player.getBitrateInfoListFor('video') || [];
            $('#fixedQ').innerHTML = l.map((b, i) => `<option value="${i}">${i}: ${b.height}p · ${Math.round(b.bitrate / 1000)} kbps</option>`).join('');
            // Usa la calidad elegida antes; si no hay ninguna, la máxima
            $('#fixedQ').value = (st.fixedQ !== undefined && st.fixedQ < l.length) ? st.fixedQ : l.length - 1; applyFixed();
        });

        st.player.on(E.ERROR, e => {
            const currentT = Date.now();
            if (currentT - lastErrorTime < 2000) return;
            lastErrorTime = currentT;

            log(`Error de red: ${e.error?.message || 'Caída total'}`);

            if (!isRecovering) {
                isRecovering = true;
                savedTime = video.currentTime;
                log(`⚠️ CONEXIÓN PERDIDA. Guardando progreso en ${savedTime.toFixed(1)}s`);
                setStatus('err', 'Reconectando...');
            }
            startRecoveryLoop(url);
        });

        st.player.on(E.QUALITY_CHANGE_RENDERED, e => {
          if (e.mediaType === 'video' && st.started && Number.isFinite(e.oldQuality)) { st.switches++; $('#sSwitch').textContent = st.switches; log(`Calidad ${e.oldQuality} → ${e.newQuality}`); }
        });
    }, 500);
  }

  function startRecoveryLoop(url) {
    if (recoveryTimeout) clearTimeout(recoveryTimeout);
    recoveryTimeout = setTimeout(() => {
        if (!isRecovering) return;
        log('Intentando reconectar al servidor...');
        setupPlayer(url, savedTime);
    }, 5000);
  }

  function load() {
    const sel = $('#videoSel'), opt = sel.options[sel.selectedIndex];
    const url = sel.value === 'custom' ? $('#mpdUrl').value.trim() : sel.value;
    if (!url) return log('Escribe la URL del MPD.');

    if (st.player) st.player.reset();
    isRecovering = false;
    lastErrorTime = 0;
    savedTime = 0;
    if (recoveryTimeout) clearTimeout(recoveryTimeout);

    Object.assign(st, { url, videoId: opt.dataset.id || 'custom', stalls: 0, stallTime: 0, stallAt: 0, switches: 0, played: 0,
                        loaded: false, started: false, running: false, t0: Date.now(), samples: [], events: [] });
    $('#log').innerHTML = ''; clearCharts();
    ['#sStalls', '#sSwitch'].forEach(i => $(i).textContent = '0');

    setupPlayer(url, 0);

    $('#sAbr').textContent = abrName();
    setStatus('wait', 'Cargando…');
  }
  function setStatus(kind, text) { $('#statusPill').className = 'pill ' + kind; $('#statusPill span').textContent = text; }

  const setIcon = p => $('#icoPlay').setAttribute('d', p ? 'M7 5h4v14H7zm6 0h4v14h-4z' : 'M8 5v14l11-7z');
  $('#btnPlay').onclick = () => { if (st.loaded) video.paused ? video.play() : video.pause(); };
  video.onclick = $('#btnPlay').onclick;
  video.onplay = () => { setIcon(true); log(st.started ? 'Reproducción reanudada' : 'Reproducción iniciada'); };
  video.onplaying = () => {
    if (st.stallAt) { st.stallTime += (Date.now() - st.stallAt) / 1000; st.stallAt = 0; log('Reproducción recuperada'); }
    st.started = true; st.running = true;
  };
  video.onwaiting = () => {
    if (st.started && !video.seeking && !st.stallAt) { st.stalls++; st.stallAt = Date.now(); $('#sStalls').textContent = st.stalls; log('Interrupción: búfer vacío'); }
  };
  video.onpause = () => { setIcon(false); if (!video.ended) log('Pausa'); };
  video.onended = () => { setIcon(false); st.running = false; setStatus('ok', 'Experimento finalizado'); log('Fin del experimento'); };
  video.ontimeupdate = () => { $('#tCur').textContent = fmt(video.currentTime); if (video.duration) $('#seek').value = video.currentTime / video.duration * 1000; };
  video.onloadedmetadata = () => $('#tDur').textContent = fmt(video.duration);
  $('#seek').oninput = e => { if (video.duration) video.currentTime = e.target.value / 1000 * video.duration; };
  $('#vol').oninput = e => video.volume = e.target.value / 100;
  $('#btnFs').onclick = () => document.fullscreenElement ? document.exitFullscreen() : $('#screen').requestFullscreen();
  $('#videoSel').onchange = e => $('#mpdUrl').hidden = e.target.value !== 'custom';
  $('#btnLoad').onclick = load;

  setInterval(() => {
    const p = st.player; if (!p || !st.loaded) return;
    const qi = p.getQualityFor('video'), q = (p.getBitrateInfoListFor('video') || [])[qi];
    const buf = p.getBufferLength('video') || 0, thr = p.getAverageThroughput('video') || 0;
    const kbps = q ? Math.round(q.bitrate / 1000) : 0, res = q ? `${q.width}x${q.height}` : '';
    if (q) { $('#mBitrate').textContent = kbps; $('#mRes').textContent = res.replace('x', '×'); $('#qBadge').textContent = `${q.height}p`; }
    $('#mBuf').textContent = buf.toFixed(1); $('#mThr').textContent = Math.round(thr);
    $('#bufFill').style.width = Math.min(buf / 30, 1) * 100 + '%';
    if (!st.running) return;
    if (!video.paused) st.played += 0.5;
    $('#sTime').textContent = fmt(st.played);
    const t = +now().toFixed(1);
    st.samples.push({ t_s: t, video_time_s: +video.currentTime.toFixed(2), bitrate_kbps: kbps, resolution: res, quality_index: qi,
      buffer_s: +buf.toFixed(2), throughput_kbps: Math.round(thr), stalls: st.stalls,
      stall_time_s: +(st.stallTime + (st.stallAt ? (Date.now() - st.stallAt) / 1000 : 0)).toFixed(2), quality_switches: st.switches, playing: !video.paused });
    pushChart(t, { bitrate: kbps, thr: Math.round(thr), buf: +buf.toFixed(1), q: qi });
  }, 500);

  const meta = () => ({ experiment_id: $('#expId').value, video_id: st.videoId, abr: st.abr, network_trace: $('#traceName').value || '' });
  function save(ext, text, type) {
    if (!st.samples.length) return log('No hay mediciones: reproduce el video primero.');
    const m = meta(), a = document.createElement('a');
    a.href = URL.createObjectURL(new Blob([text(m)], { type })); a.download = `${m.experiment_id}_${m.abr}_${m.video_id}.${ext}`;
    a.click(); URL.revokeObjectURL(a.href); log(`Exportado ${ext.toUpperCase()}`);
  }
  $('#btnCsv').onclick = () => save('csv', m => {
    const rows = st.samples.map(s => ({ ...m, ...s })), keys = Object.keys(rows[0]);
    return [keys.join(','), ...rows.map(r => keys.map(k => `"${r[k]}"`).join(','))].join('\n');
  }, 'text/csv');
  $('#btnJson').onclick = () => save('json', m => JSON.stringify({ ...m, mpd: st.url, dashjs_version: st.player?.getVersion?.(),
    exported_at: new Date().toISOString(), samples: st.samples, events: st.events }, null, 2), 'application/json');

  $('#expId').value = 'EXP-' + new Date().toISOString().slice(0, 16).replace(/[-:T]/g, '');
  renderAlgos();

  // Modo automático por URL para las pruebas desatendidas, por ejemplo:
  //   index.html?auto=1&abr=pensieve&video=sintel&traza=traza_media&id=traza_media_pensieve_run01&q=3
  // El orquestador lee window.DASHLAB_AUTO.estado: cargando -> reproduciendo -> fin (o error: ...)
  const P = new URLSearchParams(location.search);
  if (P.get('auto') === '1') {
    window.DASHLAB_AUTO = { estado: 'cargando' };
    const esperarLista = setInterval(() => {
      const sel = $('#videoSel');
      const opt = [...sel.options].find(o => o.dataset.id === (P.get('video') || 'sintel'));
      if (!opt) return;                                   // videos.json todavía no ha cargado
      clearInterval(esperarLista);
      sel.value = opt.value;
      $('#traceName').value = P.get('traza') || '';
      if (P.get('id')) $('#expId').value = P.get('id');
      if (P.get('q') !== null) st.fixedQ = +P.get('q');   // calidad para "Sin ABR"
      st.abr = P.get('abr') || 'bola';
      renderAlgos();
      $('#fixedBox').hidden = st.abr !== 'fixed';
      load();
      const arrancar = setInterval(() => {
        if (!st.loaded) return;
        clearInterval(arrancar);
        video.muted = true;
        video.play().then(() => { window.DASHLAB_AUTO.estado = 'reproduciendo'; })
                    .catch(e => { window.DASHLAB_AUTO.estado = 'error: ' + e.message; });
      }, 300);
    }, 300);
    video.addEventListener('ended', () => { window.DASHLAB_AUTO.estado = 'fin'; });
  }
})();
