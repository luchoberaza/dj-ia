'use strict';

// Dos platos, como en una cabina. Nunca suenan los dos a la vez: uno baja, se detiene, y
// recién ahí arranca el otro. Es la condición de YouTube para reproducir en automático.

const BAJADA_S = 4;       // cuánto tarda en irse un tema
const SUBIDA_S = 1.2;     // cuánto tarda en entrar el siguiente
const ESPERA_S = 20;      // si en este tiempo no arranca, se pasa al que sigue

const $ = (s) => document.querySelector(s);
const nombre = (g) => datos.nombres?.[g] || g.replace(/_/g, ' ');
const reloj = (s) => `${Math.floor(s / 60)}:${String(Math.floor(s % 60)).padStart(2, '0')}`;

function crear(etiqueta, clase, texto) {
  const e = document.createElement(etiqueta);
  if (clase) e.className = clase;
  if (texto !== undefined) e.textContent = texto;
  return e;
}

let datos = { canciones: [], generos: [], noche: null, carga: null };
const platos = [0, 1].map((i) => ({ i, player: null, listo: false, tema: null, video: null }));
let lector = null;
let vivo = 0;             // qué plato manda
let etapa = 'quieto';     // quieto | entrando | sonando | saliendo | cambiando | pausado
let desde = 0;            // cuándo empezó la etapa
let volumenAlSalir = 100;
let golpes = [];
let golpeado = null;      // a qué tema le están marcando el pulso

// ------------------------------------------------------------------ hablar con el motor

async function pedir(ruta, cuerpo) {
  const r = await fetch(ruta, cuerpo === undefined ? {} : {
    method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(cuerpo),
  });
  const respuesta = await r.json();
  if (!r.ok) throw new Error(respuesta.error || 'algo falló');
  datos = respuesta;
  dibujar();
  return datos;
}

let borrarError;
function avisar(falla) {
  const p = $('#error');
  p.textContent = falla.message || String(falla);
  p.hidden = false;
  clearTimeout(borrarError);
  borrarError = setTimeout(() => { p.hidden = true; }, 7000);
}
const intentar = (f) => async (...a) => { try { await f(...a); } catch (e) { avisar(e); } };

// ------------------------------------------------------------------------- los platos

function nuevoPlayer(id, eventos) {
  return new YT.Player(id, {
    width: '100%', height: '100%',
    playerVars: { playsinline: 1, rel: 0, origin: location.origin },
    events: eventos,
  });
}

window.onYouTubeIframeAPIReady = () => {
  for (const p of platos) {
    p.player = nuevoPlayer(`video-${p.i}`, {
      onReady: () => { p.listo = true; dibujar(); },
      onStateChange: (e) => cambioDeEstado(p, e.data),
      onError: (e) => { const video = p.video; enFila(() => noAnda(p, video, e.data)); },
    });
  }
};

function cargar(p, tema) {
  p.tema = tema;
  if (!tema || p.video === tema.video) return;
  p.video = tema.video;
  p.player.setVolume(0);
  p.player.cueVideoById({ videoId: tema.video, startSeconds: tema.entra_s });
}

function arrancar(p) {
  etapa = 'entrando';
  desde = performance.now();
  p.player.setVolume(0);
  p.player.playVideo();
}

// Los cambios de tema van de a uno. Si dos temas fallan juntos, cada falla se resuelve
// cuando terminó la anterior, con lo que quedó cargado después de ella.
let fila = Promise.resolve();
function enFila(tarea) {
  fila = fila.then(tarea).catch(avisar);
  return fila;
}

function cambioDeEstado(p, estado) {
  if (p.i !== vivo) {
    // el plato que espera no puede sonar, tampoco si alguien le da play a mano
    if (estado === YT.PlayerState.PLAYING) p.player.pauseVideo();
    return;
  }
  // el pedido de arrancar se pierde si llegó antes que el video: se repite
  if (estado === YT.PlayerState.CUED && etapa === 'entrando') p.player.playVideo();
  if (estado === YT.PlayerState.PLAYING) {
    if (etapa === 'entrando' || etapa === 'pausado') {
      if (etapa === 'entrando') anotarDuracion(p);
      etapa = 'sonando';
      desde = performance.now();
    }
  } else if (estado === YT.PlayerState.PAUSED && etapa === 'sonando') {
    etapa = 'pausado';
  } else if (estado === YT.PlayerState.ENDED && (etapa === 'sonando' || etapa === 'saliendo')) {
    etapa = 'terminado';
    enFila(cambiar);
  }
  dibujar();
}

function anotarDuracion(p) {
  const dura = p.player.getDuration();
  const c = datos.canciones.find((x) => x.video === p.video);
  if (dura && c && Math.abs((c.duracion_s || 0) - dura) > 1) {
    pedir('/api/corregir', { video: p.video, duracion_s: dura }).catch(avisar);
  }
}

// Hasta dónde llega el tema: lo que diga el motor o el final del video, lo que venga antes.
function salida(p) {
  const fin = p.player.getDuration() || Infinity;
  return Math.min(p.tema.entra_s + p.tema.suena_s, fin) - BAJADA_S;
}

setInterval(() => {
  const p = platos[vivo];
  if (!datos.noche || !p.listo || etapa === 'quieto' || etapa === 'pausado') return;
  const pasaron = (performance.now() - desde) / 1000;

  if (etapa === 'entrando' && pasaron > ESPERA_S) {
    desde = performance.now();
    const video = p.video;
    enFila(() => noAnda(p, video, 'no arrancó'));
  } else if (etapa === 'sonando') {
    p.player.setVolume(Math.round(100 * Math.min(1, pasaron / SUBIDA_S)));
    if (p.player.getCurrentTime() >= salida(p)) salir();
  } else if (etapa === 'saliendo') {
    p.player.setVolume(Math.round(volumenAlSalir * Math.max(0, 1 - pasaron / BAJADA_S)));
    if (pasaron >= BAJADA_S) { etapa = 'terminado'; enFila(cambiar); }
  }
  dibujarTiempo();
}, 100);

function salir() {
  volumenAlSalir = platos[vivo].player.getVolume();
  etapa = 'saliendo';
  desde = performance.now();
  dibujar();
}

// Cierra el tema que sonaba y arranca el que ya está cargado en el otro plato.
async function cambiar() {
  if (!datos.noche || etapa === 'cambiando') return;
  etapa = 'cambiando';
  const viejo = platos[vivo];
  const sono = Math.max(0, viejo.player.getCurrentTime() - (viejo.tema?.entra_s || 0));
  viejo.player.pauseVideo();
  try {
    await pedir('/api/siguiente', { video: viejo.video, sono_s: sono });
  } catch (e) {
    etapa = 'pausado';
    throw e;
  }
  vivo = 1 - vivo;
  ponerEnMarcha();
}

function ponerEnMarcha() {
  const noche = datos.noche;
  if (!noche?.actual) { $('#parar').click(); return; }  // se terminó la noche
  cargar(platos[vivo], noche.actual);
  arrancar(platos[vivo]);
  cargar(platos[1 - vivo], noche.proximas[0] || null);
  dibujar();
}

const MOTIVOS = {
  2: 'YouTube no reconoce el video', 5: 'el reproductor falló', 100: 'el video ya no está',
  101: 'su dueño no deja pasarlo fuera de YouTube', 150: 'su dueño no deja pasarlo fuera de YouTube',
};

async function noAnda(p, video, codigo) {
  // un tema que no arranca puede ser la conexión: se saltea, pero no se descarta
  if (MOTIVOS[codigo]) await pedir('/api/corregir', { video, fuera: MOTIVOS[codigo] });
  if (p.video !== video) return;  // ya se había cambiado
  if (p.i === vivo && datos.noche) {
    await cambiar();
  } else if (datos.noche) {
    p.video = null;
    cargar(p, datos.noche.proximas[0] || null);
  }
}

// --------------------------------------------------------------------------- dibujar

function dibujar() {
  const { noche, carga } = datos;
  const usables = datos.canciones.filter((c) => !c.motivo_fuera).length;
  $('#arranque').hidden = !!noche;
  for (const id of ['#curva', '#mandos', '#viene']) $(id).hidden = !noche;

  let texto = usables ? `${usables} temas listos` : 'Agregá una lista de YouTube para empezar';
  if (noche) texto = `Minuto ${Math.floor(noche.minuto)} de ${noche.duracion_min}`;
  if (carga && !carga.listo) texto = `Buscando datos: ${carga.hechos} de ${carga.total}`;
  $('#situacion').textContent = texto;
  $('#empezar').disabled = !usables || !platos.every((p) => p.listo);
  $('#pausa').textContent = etapa === 'pausado' ? 'Seguir' : 'Pausar';
  for (const b of [$('#pausa'), $('#saltar')]) b.disabled = !['sonando', 'pausado'].includes(etapa);

  // si el pedido cambió lo que viene, el plato que espera se vuelve a cargar
  if (noche && ['sonando', 'pausado', 'entrando'].includes(etapa)) {
    cargar(platos[1 - vivo], noche.proximas[0] || null);
    if (noche.actual?.video === platos[vivo].video) platos[vivo].tema = noche.actual;
  }

  for (const p of platos) dibujarPlato(p);
  if (noche) { dibujarCurva(); dibujarCola(); }
  dibujarPedidos();
  dibujarMusica();
}

const PALABRAS = {
  quieto: 'Listo', entrando: 'Entrando', sonando: 'Sonando', saliendo: 'Saliendo',
  terminado: 'Cambiando', cambiando: 'Cambiando', pausado: 'En pausa',
};

function etiquetaBpm(t) {
  const e = crear('span', 'bpm', (t.bpm_origen === 'genero' ? '~' : '') + Math.round(t.bpm));
  e.append(crear('small', '', ' BPM'));
  if (t.bpm_origen === 'genero') e.title = 'Estimado por el género. Con «Marcar el pulso» queda el real.';
  return e;
}

function dibujarPlato(p) {
  const caja = document.querySelector(`[data-plato="${p.i}"]`);
  const manda = !!datos.noche && p.i === vivo;
  caja.classList.toggle('suena', manda && etapa !== 'quieto');
  const ficha = caja.querySelector('.ficha');
  ficha.replaceChildren();
  if (!datos.noche || !p.tema) {
    ficha.append(crear('p', '', p.listo ? '' : 'Preparando el reproductor…'));
    return;
  }
  const estado = crear('div', 'linea');
  estado.append(crear('span', 'estado', manda ? PALABRAS[etapa] : 'Viene después'));
  if (manda) estado.append(crear('span', 'estado tiempo'));
  const linea = crear('div', 'linea');
  linea.append(crear('span', 'tema', p.tema.titulo), etiquetaBpm(p.tema));
  ficha.append(estado, linea, crear('p', '', `${p.tema.artista}, ${nombre(p.tema.genero)}`),
    crear('p', '', p.tema.porque));
  if (manda) dibujarTiempo();
}

function dibujarTiempo() {
  const p = platos[vivo];
  const e = document.querySelector('.plato.suena .tiempo');
  if (!e || !p.tema || !['sonando', 'saliendo', 'pausado'].includes(etapa)) return;
  e.textContent = `quedan ${reloj(Math.max(0, salida(p) + BAJADA_S - p.player.getCurrentTime()))}`;
}

function svg(tipo, atributos, texto) {
  const e = document.createElementNS('http://www.w3.org/2000/svg', tipo);
  for (const [k, v] of Object.entries(atributos)) e.setAttribute(k, v);
  if (texto) e.textContent = texto;
  return e;
}

function dibujarCurva() {
  const n = datos.noche, caja = $('#dibujo');
  const ancho = caja.clientWidth || 1000, alto = 132, piso = 106;
  caja.setAttribute('viewBox', `0 0 ${ancho} ${alto}`);
  const x = (m) => Math.min(ancho - 6, 6 + (m / n.duracion_min) * (ancho - 12));
  const y = (b) => piso - ((Math.min(150, Math.max(75, b)) - 75) / 75) * 92;
  const partes = [];
  let camino = '';
  n.fases.forEach((f, i) => {
    const hasta = n.fases[i + 1]?.desde_min ?? n.duracion_min;
    camino += `${i ? 'L' : 'M'}${x(f.desde_min)} ${y(f.bpm)}L${x(hasta)} ${y(f.bpm)}`;
    if (x(hasta) - x(f.desde_min) > 58) {
      partes.push(svg('text', { x: x(f.desde_min), y: alto - 6 }, nombre(f.nombre)));
    }
  });
  partes.unshift(svg('path', { d: camino, fill: 'none', stroke: 'var(--borde)', 'stroke-width': 8, 'stroke-linejoin': 'round' }));
  for (const t of n.pasados) partes.push(svg('circle', { cx: x(t.minuto), cy: y(t.bpm), r: 4, fill: 'var(--tenue)' }));
  for (const t of n.proximas) partes.push(svg('circle', { cx: x(t.minuto), cy: y(t.bpm), r: 4, fill: 'none', stroke: 'var(--tenue)', 'stroke-width': 1.5 }));
  if (n.actual) partes.push(svg('circle', { cx: x(n.minuto), cy: y(n.actual.bpm), r: 7, fill: 'var(--suena)' }));
  caja.replaceChildren(...partes);
}

function dibujarCola() {
  $('#cola').replaceChildren(...datos.noche.proximas.map((t) => {
    const li = crear('li');
    const medio = crear('div');
    medio.append(crear('div', '', `${t.artista}: ${t.titulo}`), crear('div', 'porque', t.porque));
    li.append(crear('span', 'porque', `min ${Math.floor(t.minuto)}`), medio, etiquetaBpm(t));
    return li;
  }));
}

function dibujarPedidos() {
  const caja = $('#pedidos');
  const hay = [...new Set(datos.canciones.filter((c) => !c.motivo_fuera).map((c) => c.genero))].sort();
  if (caja.dataset.generos !== hay.join()) {
    caja.dataset.generos = hay.join();
    caja.querySelectorAll('[data-genero]').forEach((b) => b.remove());
    for (const g of hay) {
      const b = crear('button', '', `Más ${nombre(g)}`);
      b.type = 'button';
      b.dataset.genero = g;
      caja.append(b);
    }
  }
  const votos = datos.noche?.votos || {};
  caja.querySelectorAll('[data-genero]').forEach((b) => b.classList.toggle('pedido', !!votos[b.dataset.genero]));
}

let ultimaLista = '';
function dibujarMusica() {
  const { carga } = datos;
  let aviso = '';
  if (carga?.error) aviso = `No se pudo cargar: ${carga.error}`;
  else if (carga?.listo) aviso = `Se sumaron ${carga.sumados} temas de ${nombre(carga.genero)}`;
  else if (carga) aviso = `Buscando datos: ${carga.hechos} de ${carga.total}`;
  $('#aviso-carga').textContent = aviso;

  const huella = JSON.stringify(datos.canciones);
  if ($('#musica').hidden || huella === ultimaLista) return;
  ultimaLista = huella;
  if (!$('#genero').options.length) {
    $('#genero').append(...datos.generos.map((g) => new Option(nombre(g), g)));
    $('#genero').value = 'reggaeton';
  }
  $('#lista').replaceChildren(...datos.canciones.map(filaDeMusica));
}

const ORIGEN = { deezer: 'de Deezer', marcado: 'marcado a mano', genero: 'estimado' };

function filaDeMusica(c) {
  const tr = crear('tr', c.motivo_fuera ? 'fuera' : '');
  const tema = crear('td', '', `${c.artista}: ${c.titulo}`);
  if (c.motivo_fuera) tema.append(crear('small', '', `No se pasa: ${c.motivo_fuera}`));

  const genero = crear('select');
  genero.setAttribute('aria-label', 'Género');
  genero.append(...datos.generos.map((g) => new Option(nombre(g), g, false, g === c.genero)));
  genero.onchange = intentar(() => pedir('/api/corregir', { video: c.video, genero: genero.value }));

  const numero = (campo, valor, pie, etiqueta) => {
    const td = crear('td');
    const e = crear('input');
    Object.assign(e, { type: 'number', value: valor, min: campo === 'bpm' ? 40 : 0, step: 'any' });
    e.setAttribute('aria-label', etiqueta);
    e.onchange = intentar(() => pedir('/api/corregir', { video: c.video, [campo]: e.value }));
    td.append(e, crear('small', '', pie));
    return td;
  };

  const boton = crear('button', 'suave', c.motivo_fuera ? 'Volver a usar' : 'No pasar');
  boton.type = 'button';
  boton.onclick = intentar(() => pedir('/api/corregir', { video: c.video, fuera: c.motivo_fuera ? '' : 'lo sacaste vos' }));

  const tdGenero = crear('td');
  tdGenero.append(genero);
  const tdBoton = crear('td');
  tdBoton.append(boton);
  tr.append(tema, tdGenero, numero('bpm', c.bpm, ORIGEN[c.bpm_origen], 'BPM'),
    numero('entra_s', c.entra_s, 'segundos', 'Segundo en que entra'), tdBoton);
  return tr;
}

// ------------------------------------------------------------------------- agregar música

// Los temas de una lista los dice el propio reproductor de YouTube: no hace falta clave.
function leerLista(lista) {
  $('#lector').hidden = false;
  return new Promise((bien, mal) => {
    const vence = setTimeout(() => mal(new Error('YouTube no entregó esa lista. Fijate que sea pública')), 15000);
    const mirar = setInterval(() => {
      const ids = lector?.getPlaylist?.();
      if (ids?.length) { clearInterval(mirar); clearTimeout(vence); bien(ids); }
    }, 300);
    setTimeout(() => clearInterval(mirar), 15000);
    const cue = () => lector.cuePlaylist({ listType: 'playlist', list: lista });
    lector?.destroy?.();
    $('#lector').replaceChildren(Object.assign(crear('div'), { id: 'video-lector' }));
    lector = nuevoPlayer('video-lector', { onReady: cue });
  }).finally(() => { $('#lector').hidden = true; });
}

$('#alta').onsubmit = intentar(async (e) => {
  e.preventDefault();
  const boton = e.submitter;
  const url = new URL($('#link').value);
  if (!/(^|\.)(youtube\.com|youtu\.be)$/.test(url.hostname)) throw new Error('Tiene que ser un link de YouTube');
  const lista = url.searchParams.get('list');
  const video = url.searchParams.get('v') || (url.hostname === 'youtu.be' ? url.pathname.slice(1) : null);
  if (!lista && !video) throw new Error('Ese link no es de una lista ni de un tema');
  boton.disabled = true;
  try {
    const videos = lista ? await leerLista(lista) : [video];
    await pedir('/api/agregar', { videos, genero: $('#genero').value });
    $('#link').value = '';
    seguirCarga();
  } finally { boton.disabled = false; }
});

async function seguirCarga() {
  while (datos.carga && !datos.carga.listo) {
    await new Promise((r) => setTimeout(r, 1000));
    await pedir('/api/estado').catch(avisar);
  }
}

// ------------------------------------------------------------------------------ mandos

$('#ver-musica').onclick = (e) => {
  const caja = $('#musica');
  caja.hidden = !caja.hidden;
  e.currentTarget.setAttribute('aria-expanded', String(!caja.hidden));
  dibujarMusica();
  if (!caja.hidden) caja.scrollIntoView({ behavior: 'smooth' });
};

$('#empezar').onclick = intentar(async () => {
  await pedir('/api/empezar', { duracion_min: Number($('#duracion').value), tope_s: Number($('#tope').value) || null });
  vivo = 0;
  ponerEnMarcha();
});
$('#pausa').onclick = () => {
  const p = platos[vivo].player;
  if (etapa === 'pausado') p.playVideo(); else p.pauseVideo();
};
$('#saltar').onclick = () => { if (etapa === 'pausado') { etapa = 'terminado'; enFila(cambiar); } else salir(); };
$('#parar').onclick = intentar(async () => {
  etapa = 'quieto';
  for (const p of platos) { p.player.stopVideo(); p.tema = null; p.video = null; }
  await pedir('/api/parar', {});
});
$('#pedidos').onclick = intentar(async (e) => {
  const b = e.target.closest('button');
  if (!b) return;
  await pedir('/api/votar', b.dataset.genero ? { genero: b.dataset.genero } : { energia: Number(b.dataset.energia) });
});

// Se toca al ritmo; con ocho golpes parejos queda guardado el tempo del tema que suena.
const golpear = intentar(async () => {
  if (!['sonando', 'saliendo'].includes(etapa)) return;
  const ahora = performance.now();
  if (golpeado !== platos[vivo].video) golpes = [];
  golpeado = platos[vivo].video;
  if (golpes.length && ahora - golpes.at(-1) > 2000) golpes = [];
  golpes.push(ahora);
  const boton = $('#pulso');
  if (golpes.length < 8) { boton.textContent = `Seguí: ${golpes.length} de 8`; return; }
  const pasos = golpes.slice(1).map((t, i) => t - golpes[i]).sort((a, b) => a - b);
  golpes = [];
  boton.textContent = 'Marcar el pulso';
  await pedir('/api/corregir', { video: platos[vivo].video, bpm: 60000 / pasos[3] });
});
$('#pulso').onclick = golpear;
document.addEventListener('keydown', (e) => {
  if (e.key.toLowerCase() === 't' && !e.repeat && !e.target.closest?.('input, select')) golpear();
});
// Le avisa al programa que la página sigue abierta: sin página, se cierra solo.
setInterval(() => { fetch('/api/sigo').catch(() => {}); }, 20000);
addEventListener('resize', () => { if (datos.noche) dibujarCurva(); });

// ------------------------------------------------------------------------------ inicio

intentar(async () => {
  await pedir('/api/estado');
  // si se recargó la página en medio de la noche, el navegador exige un clic para sonar
  if (datos.noche) await pedir('/api/parar', {});
  if (!datos.canciones.length) $('#ver-musica').click();
  seguirCarga();
  const s = crear('script');
  s.src = 'https://www.youtube.com/iframe_api';
  s.onerror = () => avisar(new Error('No se pudo cargar YouTube. Fijate la conexión'));
  document.head.append(s);
})();
