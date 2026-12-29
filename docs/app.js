'use strict';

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
const engineUrl = () => new URL('pellicule.py', document.baseURI).href;
const ashell = (command) => 'ashell:' + encodeURIComponent(command);
// Le moteur retient son adresse : ensuite, il se met à jour lui-même.
const installCommand = () =>
  `curl -fsSL --connect-timeout 10 -m 60 ${engineUrl()} -o ${ENGINE}\npython3 ${ENGINE} install ${engineUrl()}`;
const getCommand = (ids, quality) => `python3 ${ENGINE} get -q ${quality} ids:${ids.join(',')}`;

/* ---------- Mémoire ---------- */

const memory = Object.assign(
  { ready: false, home: false, ashell: false, sent: false, quality: 1080, history: [], titles: {} },
  (() => { try { return JSON.parse(localStorage.getItem('pellicule')) || {}; } catch { return {}; } })(),
);
function remember(changes) {
  Object.assign(memory, changes);
  try { localStorage.setItem('pellicule', JSON.stringify(memory)); } catch { /* navigation privée */ }
}

/* ---------- Affichage ---------- */

const $ = (selector) => document.querySelector(selector);
const links = $('#links');
let ids = [];

function element(tag, props = {}, ...children) {
  const node = Object.assign(document.createElement(tag), props);
  node.append(...children);
  return node;
}

function picture(id) {
  const image = element('img', { src: `https://i.ytimg.com/vi/${id}/mqdefault.jpg`, alt: '', width: 320, height: 180 });
  image.addEventListener('error', () => image.remove());
  return image;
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

function titled(tag, className, id, prefix = '') {
  const node = element(tag, { className, textContent: prefix + (memory.titles[id] || '…') });
  loadTitle(id).then((title) => {
    node.textContent = prefix + (title || (title === false ? 'Vidéo privée ou introuvable' : id));
  });
  return node;
}

function drawStrip() {
  const frames = ids.map((id, index) => {
    const remove = element('button', { type: 'button', className: 'remove', textContent: '×' });
    remove.setAttribute('aria-label', `Retirer la vidéo ${index + 1}`);
    remove.addEventListener('click', () => { setIds(ids.filter((other) => other !== id)); links.value = ids.map(shortLink).join('\n'); fitField(); });
    const frame = element('figure', { className: 'frame' }, element('div', { className: 'picture' }, picture(id), remove));
    frame.append(titled('figcaption', '', id, `${index + 1} ▸ `));
    return frame;
  });
  if (!frames.length) {
    frames.push(element('figure', { className: 'frame blank' },
      element('div', { className: 'picture' }, element('p', { textContent: 'Colle un lien, la vidéo apparaît ici.' })),
      element('figcaption', { textContent: '0 ▸' })));
  }
  $('#strip').replaceChildren(...frames);
  $('#strip').classList.toggle('many', frames.length > 1);
}

const shortLink = (id) => `https://youtu.be/${id}`;

function fitField() {
  links.style.height = 'auto';
  links.style.height = `${links.scrollHeight}px`;
}

function setIds(next) {
  ids = next;
  drawStrip();
  const button = $('#go');
  button.disabled = !ids.length;
  button.textContent = ids.length > 1 ? `Télécharger ${ids.length} vidéos dans Photos` : 'Télécharger dans Photos';
}

function readLinks() {
  const text = links.value.trim();
  setIds(videoIds(text));
  fitField();
  notice('');
  let hint = '';
  if (text && !ids.length) {
    hint = /list=/.test(text)
      ? 'C’est une playlist. Ouvre une de ses vidéos et copie son lien.'
      : 'Pas de vidéo YouTube dans ce texte. Copie le lien avec Partager, puis Copier le lien.';
  }
  $('#hint').textContent = hint;
}

function notice(text) {
  $('#notice').hidden = !text;
  $('#notice').textContent = text;
}

function drawHistory() {
  const rows = memory.history.map((id) => {
    const again = element('button', { type: 'button', textContent: 'Reprendre' });
    loadTitle(id).then((title) => again.setAttribute('aria-label', `Reprendre\u00a0: ${title || id}`));
    again.addEventListener('click', () => { links.value = shortLink(id); readLinks(); scrollTo({ top: 0 }); });
    return element('li', {}, element('span', { className: 'thumb' }, picture(id)), titled('span', 'title', id), again);
  });
  $('#history').hidden = !rows.length;
  $('#history ul').replaceChildren(...rows);
}

const standalone = () => navigator.standalone === true || matchMedia('(display-mode: standalone)').matches;

function draw() {
  $('#setup').hidden = memory.ready;
  $('#app').hidden = !memory.ready;
  const home = memory.home || standalone();
  const current = !home ? 'step-home' : !memory.ashell ? 'step-ashell' : 'step-engine';
  let passed = true;
  for (const step of document.querySelectorAll('.steps > li')) {
    if (step.id === current) passed = false;
    step.className = step.id === current ? 'current' : passed ? 'done' : 'later';
    if (step.id === current) step.setAttribute('aria-current', 'step'); else step.removeAttribute('aria-current');
  }
  $('#step-engine').classList.toggle('sent', memory.sent);
  drawHistory();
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
  // « click » et pas « pointerdown » : effacer le message pendant l'appui déplacerait les boutons.
  for (const type of ['click', 'input']) {
    document.addEventListener(type, () => { waiting.abort(); tell(''); }, { signal, capture: true });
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
  'skip-home': () => { remember({ home: true }); draw(); },
  'has-ashell': () => { remember({ ashell: true }); draw(); },
  install: () => {
    // Le même bouton existe dans l'installation et dans l'aide.
    const tell = (text) => { for (const node of document.querySelectorAll('.install-notice')) node.textContent = text; };
    remember({ sent: true });
    draw();
    openAshell(installCommand(), tell, () => tell(''));
  },
  ready: () => { waiting?.abort(); remember({ ready: true }); draw(); scrollTo({ top: 0 }); },
  restart: () => { $('#help').close(); remember({ ready: false, home: false, ashell: false, sent: false }); draw(); scrollTo({ top: 0 }); },
  help: () => $('#help').showModal(),
  'close-help': () => $('#help').close(),
  copy: async (button) => {
    try { await navigator.clipboard.writeText($('#shortcut-command').textContent); button.textContent = 'Copié'; }
    catch { getSelection().selectAllChildren($('#shortcut-command')); }
  },
  paste: async () => {
    try {
      const text = (await navigator.clipboard.readText()).trim();
      const fresh = videoIds(text).filter((id) => !ids.includes(id));
      // Un nouveau lien s'ajoute aux précédents.
      links.value = ids.length && fresh.length ? [...ids, ...fresh].map(shortLink).join('\n') : text || links.value;
      readLinks();
    } catch { links.focus(); }
  },
  download: () => {
    const sent = [...ids];
    if (!sent.length) return;
    openAshell(getCommand(sent, memory.quality), notice, () => {
      remember({ history: [...new Set([...sent, ...memory.history])].slice(0, 12) });
      links.value = '';
      readLinks();
      drawHistory();
      notice('Envoyé à a-Shell. La vidéo est dans Photos quand il affiche «\u00a0Terminé\u00a0».');
    });
  },
};

document.addEventListener('click', (event) => {
  const target = event.target.closest('[data-action]');
  if (target) actions[target.dataset.action](target);
});
links.addEventListener('input', readLinks);
for (const radio of document.querySelectorAll('[name=quality]')) {
  radio.checked = Number(radio.value) === memory.quality;
  radio.addEventListener('change', () => remember({ quality: Number(radio.value) }));
}

$('#shortcut-command').textContent = `python3 ${ENGINE} get ""`;
readLinks();
draw();

if ('serviceWorker' in navigator) navigator.serviceWorker.register('sw.js').catch(() => {});
