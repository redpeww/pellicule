'use strict'; // version pellicule-e4533b3d63

/* ---------- Liens (mêmes règles que video_ids() dans pellicule.py) ---------- */

const VIDEO = /(?:youtube(?:-nocookie)?\.com\/(?:[^\s"'<>]*?[?&]v=|(?:shorts|live|embed|v|e)\/)|youtu\.be\/)([A-Za-z0-9_-]{11})(?![A-Za-z0-9_-])/gi;

function videoIds(text) {
  for (let i = 0; i < 3; i++) {
    let decoded;
    try { decoded = decodeURIComponent(text); } catch { break; }
    if (decoded === text) break;
    text = decoded;
  }
  return [...new Set([...text.matchAll(VIDEO)].map((m) => m[1]))];
}

/* ---------- Commandes envoyées à a-Shell ---------- */

const ENGINE = '~/Documents/pellicule.py';
const FRESH = '~/Documents/pellicule-neuf.py';
const engineUrl = () => new URL('pellicule.py', document.baseURI).href;
const ashell = (command) => 'ashell:' + encodeURIComponent(command);
// Le nouveau fichier remplace l'ancien lui-même, donc seulement s'il est arrivé entier.
// Il retient son adresse : ensuite, il se met à jour seul.
const installCommand = () =>
  `curl -fsSL --connect-timeout 10 -m 60 ${engineUrl()} -o ${FRESH}\npython3 ${FRESH} install ${engineUrl()}`;
const getCommand = (ids, quality) => `python3 ${ENGINE} get -q ${quality} ids:${ids.join(',')}`;

/* ---------- Mémoire ---------- */

const memory = Object.assign(
  { ready: false, home: false, ashell: false, sent: false, quality: 1080, ids: [], history: [], titles: {} },
  (() => { try { return JSON.parse(localStorage.getItem('pellicule')) || {}; } catch { return {}; } })(),
);
function remember(changes) {
  Object.assign(memory, changes);
  try { localStorage.setItem('pellicule', JSON.stringify(memory)); } catch { /* navigation privée */ }
}

/* ---------- Affichage ---------- */

const $ = (selector) => document.querySelector(selector);
const links = $('#links');
let ids = memory.ids; // gardés : iOS recharge la page si on part chercher un autre lien

function element(tag, props = {}, ...children) {
  const node = Object.assign(document.createElement(tag), props);
  node.append(...children);
  return node;
}

function icon(path) {
  const svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
  svg.setAttribute('viewBox', '0 0 24 24');
  svg.setAttribute('class', 'glyph');
  svg.setAttribute('aria-hidden', 'true');
  svg.append(document.createElementNS('http://www.w3.org/2000/svg', 'path'));
  svg.firstChild.setAttribute('d', path);
  return svg;
}

/* YouTube répond par une image grise de 120 px quand la taille demandée n'existe pas. */
function picture(id, large = false) {
  const sizes = large ? ['hq720', 'mqdefault'] : ['mqdefault'];
  const image = element('img', { alt: '' });
  const next = () => {
    const size = sizes.shift();
    if (size) image.src = `https://i.ytimg.com/vi/${id}/${size}.jpg`; else image.remove();
  };
  image.addEventListener('load', () => { if (image.naturalWidth === 120) next(); });
  image.addEventListener('error', next);
  next();
  return element('div', { className: 'picture' }, image);
}

/* Titre donné par YouTube. false : la vidéo n'existe pas ou est privée.
   401 veut seulement dire que l'intégration sur d'autres sites est interdite. */
async function loadTitle(id) {
  if (memory.titles[id]) return memory.titles[id];
  try {
    const link = encodeURIComponent(`https://www.youtube.com/watch?v=${id}`);
    const reply = await fetch(`https://www.youtube.com/oembed?format=json&url=${link}`, { signal: AbortSignal.timeout?.(8000) });
    if ([400, 403, 404].includes(reply.status)) return false;
    const { title } = await reply.json();
    const kept = [...ids, ...memory.history];
    remember({ titles: Object.fromEntries(Object.entries({ ...memory.titles, [id]: title }).filter(([key]) => key === id || kept.includes(key))) });
    return title;
  } catch { return ''; }
}

function titled(id) {
  const node = element('p', { className: 'title', textContent: memory.titles[id] || '…' });
  loadTitle(id).then((title) => {
    node.textContent = title || (title === false ? 'Vidéo privée ou introuvable' : id);
  });
  return node;
}

const unique = (list) => [...new Set(list)];

function setIds(next) {
  ids = unique(next);
  remember({ ids });
  const list = $('#videos');
  list.hidden = !ids.length;
  list.classList.toggle('single', ids.length === 1);
  list.replaceChildren(...ids.map((id, index) => {
    const remove = element('button', { type: 'button', className: 'remove' }, element('span', {}, icon('M6 6l12 12M18 6L6 18')));
    remove.setAttribute('aria-label', `Retirer la vidéo ${index + 1}`);
    remove.addEventListener('click', () => setIds(ids.filter((other) => other !== id)));
    return element('li', {}, picture(id, ids.length === 1), titled(id), remove);
  }));
  $('#go').disabled = !ids.length;
  $('#go').textContent = ids.length > 1 ? `Télécharger ${ids.length} vidéos` : 'Télécharger dans Photos';
}

const HINT = 'Dans YouTube\u00a0: Partager, puis Copier le lien.';
function hint(text) {
  $('#hint').textContent = text || (ids.length ? '' : HINT);
  $('#hint').classList.toggle('alert', !!text);
}

/* Un lien reconnu devient une vidéo dans la liste, et le champ se vide pour le suivant. */
function readLinks() {
  const text = links.value.trim();
  const found = videoIds(text);
  if (text) notice('');
  if (found.length) {
    const known = found.every((id) => ids.includes(id));
    setIds([...ids, ...found]);
    links.value = '';
    links.blur();
    hint('');
    if (known) $('#hint').textContent = 'Déjà dans la liste.';
    return;
  }
  hint(!text ? '' : /list=/.test(text)
    ? 'C’est une playlist. Ouvre une de ses vidéos et copie son lien.'
    : 'Pas de vidéo YouTube dans ce texte. Dans YouTube, touche Partager, puis Copier le lien.');
}

function notice(text) {
  $('#notice').hidden = !text;
  $('#notice').textContent = text;
}

function drawHistory() {
  const rows = memory.history.map((id) => {
    const again = element('button', { type: 'button', className: 'pill', textContent: 'Reprendre' });
    loadTitle(id).then((title) => again.setAttribute('aria-label', `Reprendre\u00a0: ${title || id}`));
    again.addEventListener('click', () => { setIds([...ids, id]); hint(''); notice(''); scrollTo({ top: 0 }); });
    return element('li', {}, picture(id), titled(id), again);
  });
  $('#history').hidden = !rows.length;
  $('#history ul').replaceChildren(...rows);
}

const standalone = () => navigator.standalone === true || matchMedia('(display-mode: standalone)').matches;

function draw() {
  $('#setup').hidden = memory.ready;
  $('#app').hidden = !memory.ready;
  const steps = [...document.querySelectorAll('.step')];
  const current = !(memory.home || standalone()) ? 0 : !memory.ashell ? 1 : 2;
  steps.forEach((step, index) => { step.hidden = index !== current; });
  $('#progress').textContent = `Étape ${current + 1} sur ${steps.length}`;
  $('#back').hidden = current === 0 || (current === 1 && standalone());
  $('#step-engine').classList.toggle('sent', memory.sent);
  drawHistory();
}

/* Change d'étape, puis place la lecture vocale sur le nouveau titre. */
function go(changes) {
  remember(changes);
  draw();
  scrollTo({ top: 0 });
  $('.step:not([hidden]) h1').focus({ preventScroll: true });
}

/* ---------- Ouverture d'a-Shell ---------- */

let waiting;

// Quand a-Shell s'ouvre, cette page passe à l'arrière-plan : c'est notre seul signe de réussite.
// Toucher la page prouve l'inverse, car la question d'iOS la bloque : on arrête alors d'attendre.
function openAshell(command, tell, onLeave) {
  waiting?.abort();
  waiting = new AbortController();
  const { signal } = waiting;
  if (navigator.onLine === false) { tell('Pas de connexion internet. Réessaie une fois connecté.'); return; }
  tell('Si iOS demande la permission d’ouvrir a-Shell, touche «\u00a0Ouvrir\u00a0».');
  let late = false;
  const timer = setTimeout(() => {
    late = true;
    tell('Toujours ici\u00a0? Vérifie que a-Shell mini est installé, puis réessaie.');
  }, 8000);
  signal.addEventListener('abort', () => clearTimeout(timer));
  // Le message s'efface après l'appui, pas pendant : sinon les boutons bougent sous le doigt.
  const mine = waiting;
  for (const type of ['pointerup', 'pointercancel', 'input']) {
    document.addEventListener(type, () => {
      mine.abort();
      setTimeout(() => { if (waiting === mine) tell(''); }, 400);
    }, { signal, capture: true });
  }
  document.addEventListener('visibilitychange', () => {
    if (document.visibilityState !== 'hidden') return;
    waiting.abort();
    // Après une longue attente, la personne est peut-être partie ailleurs : on ne conclut rien.
    if (late) tell('Si a-Shell s’est ouvert, attends qu’il affiche «\u00a0Terminé\u00a0». Sinon, réessaie.');
    else onLeave();
  }, { signal });
  location.href = ashell(command);
}

/* ---------- Actions ---------- */

const actions = {
  'skip-home': () => go({ home: true }),
  'has-ashell': () => go({ ashell: true }),
  back: () => go(memory.ashell ? { ashell: false } : { home: false }),
  install: () => {
    // Le même bouton existe dans l'installation et dans l'aide.
    const tell = (text) => { for (const node of document.querySelectorAll('.install-notice')) node.textContent = text; };
    remember({ sent: true });
    draw();
    openAshell(installCommand(), tell, () => tell(''));
  },
  ready: () => { waiting?.abort(); remember({ ready: true }); draw(); scrollTo({ top: 0 }); },
  restart: () => { $('#help').close(); go({ ready: false, home: false, ashell: false, sent: false }); },
  help: () => $('#help').showModal(),
  'close-help': () => $('#help').close(),
  copy: async (button) => {
    try { await navigator.clipboard.writeText($('#shortcut-command').textContent); button.textContent = 'Copié'; }
    catch { getSelection().selectAllChildren($('#shortcut-command')); }
  },
  paste: async () => {
    try {
      const text = (await navigator.clipboard.readText()).trim();
      links.value = text;
      readLinks();
      if (!text) hint('Rien à coller. Copie d’abord un lien dans YouTube.');
    } catch { links.focus(); }
  },
  download: () => {
    const sent = [...ids];
    if (!sent.length) return;
    openAshell(getCommand(sent, memory.quality), notice, () => {
      remember({ history: unique([...sent, ...memory.history]).slice(0, 12) });
      setIds([]);
      hint('');
      drawHistory();
      notice('Envoyé à a-Shell. La vidéo est dans Photos quand il affiche «\u00a0Terminé\u00a0». Sinon, touche Reprendre.');
    });
  },
};

document.addEventListener('click', (event) => {
  const target = event.target.closest('[data-action]');
  if (target) actions[target.dataset.action](target);
});
// Pendant la frappe lettre à lettre, on attend la fin (touche OK ou sortie du champ).
links.addEventListener('input', ({ inputType = '', data }) => {
  if (inputType.startsWith('delete') || (inputType === 'insertText' && data?.length === 1)) hint(''); else readLinks();
});
links.addEventListener('change', readLinks);
links.addEventListener('keydown', (event) => { if (event.key === 'Enter') { event.preventDefault(); readLinks(); } });
for (const radio of document.querySelectorAll('[name=quality]')) {
  radio.checked = Number(radio.value) === memory.quality;
  radio.addEventListener('change', () => remember({ quality: Number(radio.value) }));
}

$('#shortcut-command').textContent = `python3 ${ENGINE} get ""`;
setIds(ids);
hint('');
draw();

// Une nouvelle version arrive entière en arrière-plan : on l'affiche si personne n'a encore rien touché.
if ('serviceWorker' in navigator) {
  let calm = !!navigator.serviceWorker.controller;
  document.addEventListener('pointerdown', () => { calm = false; }, { once: true, capture: true });
  navigator.serviceWorker.addEventListener('controllerchange', () => { if (calm) location.reload(); calm = false; });
  navigator.serviceWorker.register('sw.js').catch(() => {});
}
