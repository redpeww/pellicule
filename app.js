'use strict'; // version pellicule-ede1cdc5ef

/* ---------- Liens (mêmes règles que video_links() dans pellicule.py) ---------- */

const VIDEO = /(?:youtube(?:-nocookie)?\.com\/(?:[^\s"'<>]*?[?&]v=|(?:shorts|live|embed|v|e)\/)|youtu\.be\/)([A-Za-z0-9_-]{11})(?![A-Za-z0-9_-])/gi;
const YOUTUBE = /^https?:\/\/([\w-]+\.)*(youtube(-nocookie)?\.com|youtu\.be)([:/?#]|$)/i;
// Deux liens collés l'un à l'autre sont séparés ; un lien passé en paramètre (?u=https://…) reste entier.
const WEB = /https?:\/\/(?:[=/]https?:\/\/|(?!https?:\/\/)[^\s"'<>])+/gi;

const BARE = /(?:^|\s)((?:[a-z0-9-]+\.)+[a-z]{2,}\/[^\s"'<>]+)/gi; // adresse tapée sans https://

const unique = (list) => [...new Set(list)];

function decode(text) {
  for (let i = 0; i < 3; i++) {
    let decoded;
    try { decoded = decodeURIComponent(text); } catch { break; }
    if (decoded === text) break;
    text = decoded;
  }
  return text;
}

/* Une vidéo YouTube est désignée par son identifiant (11 signes), les autres par leur adresse. */
function videoLinks(text) {
  if (!text.match(WEB)) text = decode(text).replace(BARE, ' https://$1');
  return unique((text.match(WEB) || [text]).flatMap((url) => {
    const ids = [...decode(url).matchAll(VIDEO)].map((match) => match[1]);
    if (ids.length || YOUTUBE.test(url)) return ids;
    url = url.replace(/[.,;:!?…»]+$/, '');
    if (url.endsWith(')') && !url.includes('(')) url = url.slice(0, -1);
    return /^https?:\/\/[^/?#\s]+\.[^/?#\s.]+/i.test(url) ? [url] : [];
  }));
}
const isYoutube = (link) => !link.includes('/');

/* Ce qu'on affiche pour une vidéo qui ne vient pas de YouTube : « TikTok · @nom ». */
const SITES = [[/(^|\.)(x|twitter)\.com$/, 'X'], [/(^|\.)tiktok\.com$/, 'TikTok'], [/(^|\.)instagram\.com$/, 'Instagram']];
function describe(link) {
  try {
    const { hostname, pathname } = new URL(link);
    const site = SITES.find(([pattern]) => pattern.test(hostname))?.[1];
    const path = decode(pathname).replace(/\/$/, '');
    if (!site) return hostname.replace(/^www\./, '') + path;
    const author = path.match(/^\/@?([^/]+)\/(?:status|video|photo)\//)?.[1];
    return `${site} · ${author && author !== 'i' ? `@${author}` : path.split('/').pop()}`;
  } catch { return link; }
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
// En base64, aucun signe d'une adresse ne peut être compris comme une commande.
const encoded = (list) => btoa(String.fromCharCode(...new TextEncoder().encode(
  list.map((link) => (isYoutube(link) ? `https://youtu.be/${link}` : link)).join('\n'),
))).replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '');
function getCommand(list, quality, format) {
  if (format === 'mp4' && list.every(isYoutube)) return `python3 ${ENGINE} get -q ${quality} ids:${list.join(',')}`;
  // La première ligne met à jour un moteur 1.x, qui ne connaît ni le MP3 ni les autres sites. Sinon, elle ne fait rien.
  return `python3 ${ENGINE} update 2\npython3 ${ENGINE} get ${format === 'mp3' ? '-f mp3' : `-q ${quality}`} liens:${encoded(list)}`;
}

/* ---------- Mémoire ---------- */

const memory = Object.assign(
  { ready: false, home: false, ashell: false, sent: false, format: 'mp4', quality: 1080, ids: [], history: [], titles: {} },
  (() => { try { return JSON.parse(localStorage.getItem('pellicule')) || {}; } catch { return {}; } })(),
);
function remember(changes) {
  Object.assign(memory, changes);
  try { localStorage.setItem('pellicule', JSON.stringify(memory)); } catch { /* navigation privée */ }
}

/* ---------- Affichage ---------- */

const $ = (selector) => document.querySelector(selector);
const links = $('#links');
let chosen = memory.ids; // gardés : iOS recharge la page si on part chercher un autre lien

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

/* Seul YouTube donne une image sans compte ni suivi ; ailleurs, un simple symbole.
   YouTube répond par une image grise de 120 px quand la taille demandée n'existe pas. */
function picture(id, large = false) {
  if (!isYoutube(id)) return element('div', { className: 'picture plain' }, icon('M9 6.5v11l9-5.5z'));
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
  if (!isYoutube(id)) return describe(id);
  if (memory.titles[id]) return memory.titles[id];
  try {
    const link = encodeURIComponent(`https://www.youtube.com/watch?v=${id}`);
    const reply = await fetch(`https://www.youtube.com/oembed?format=json&url=${link}`, { signal: AbortSignal.timeout?.(8000) });
    if ([400, 403, 404].includes(reply.status)) return false;
    const { title } = await reply.json();
    const kept = [...chosen, ...memory.history];
    remember({ titles: Object.fromEntries(Object.entries({ ...memory.titles, [id]: title }).filter(([key]) => key === id || kept.includes(key))) });
    return title;
  } catch { return ''; }
}

function titled(id) {
  const node = element('p', { className: 'title', textContent: isYoutube(id) ? memory.titles[id] || '…' : describe(id) });
  loadTitle(id).then((title) => {
    node.textContent = title || (title === false ? 'Vidéo privée ou introuvable' : id);
  });
  return node;
}

function setChosen(next) {
  chosen = unique(next);
  remember({ ids: chosen });
  const list = $('#videos');
  const large = chosen.length === 1 && isYoutube(chosen[0]);
  list.hidden = !chosen.length;
  list.classList.toggle('single', large);
  list.replaceChildren(...chosen.map((link, index) => {
    const remove = element('button', { type: 'button', className: 'remove' }, element('span', {}, icon('M6 6l12 12M18 6L6 18')));
    remove.setAttribute('aria-label', `Retirer la vidéo ${index + 1}`);
    remove.addEventListener('click', () => setChosen(chosen.filter((other) => other !== link)));
    return element('li', {}, picture(link, large), titled(link), remove);
  }));
  drawButton();
}

function drawButton() {
  const sound = memory.format === 'mp3';
  $('#quality').hidden = sound;
  $('#go').disabled = !chosen.length;
  $('#go').textContent = chosen.length > 1 ? `Télécharger ${chosen.length} ${sound ? 'MP3' : 'vidéos'}`
    : `Télécharger dans ${sound ? 'Fichiers' : 'Photos'}`;
}

const HINT = 'YouTube, X, TikTok, Instagram, ou une page web avec une vidéo.';
function hint(text) {
  $('#hint').textContent = text || (chosen.length ? '' : HINT);
  $('#hint').classList.toggle('alert', !!text);
}

/* Un lien reconnu devient une vidéo dans la liste, et le champ se vide pour le suivant. */
function readLinks() {
  const text = links.value.trim();
  const found = videoLinks(text);
  if (text) notice('');
  if (found.length) {
    const known = found.every((link) => chosen.includes(link));
    setChosen([...chosen, ...found]);
    links.value = '';
    links.blur();
    hint('');
    if (known) $('#hint').textContent = 'Déjà dans la liste.';
    return;
  }
  hint(!text ? '' : /list=/.test(text)
    ? 'C’est une playlist. Ouvre une de ses vidéos et copie son lien.'
    : `${/youtu/i.test(text) ? 'Ce lien YouTube n’est pas celui d’une vidéo' : 'Pas de lien dans ce texte'}. Ouvre la vidéo, touche Partager, puis Copier le lien.`);
}

function notice(text) {
  $('#notice').hidden = !text;
  $('#notice').textContent = text;
}

function drawHistory() {
  const rows = memory.history.map((id) => {
    const again = element('button', { type: 'button', className: 'pill', textContent: 'Reprendre' });
    loadTitle(id).then((title) => again.setAttribute('aria-label', `Reprendre\u00a0: ${title || id}`));
    again.addEventListener('click', () => { setChosen([...chosen, id]); hint(''); notice(''); scrollTo({ top: 0 }); });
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
      if (!text) hint('Rien à coller. Copie d’abord le lien d’une vidéo.');
    } catch { links.focus(); }
  },
  download: () => {
    const sent = [...chosen];
    if (!sent.length) return;
    const place = memory.format === 'mp3' ? 'Le MP3 est dans Fichiers' : 'La vidéo est dans Photos';
    openAshell(getCommand(sent, memory.quality, memory.format), notice, () => {
      remember({ history: unique([...sent, ...memory.history]).slice(0, 12) });
      setChosen([]);
      hint('');
      drawHistory();
      notice(`Envoyé à a-Shell. ${place} quand il affiche «\u00a0Terminé\u00a0». Sinon, touche Reprendre.`);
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
for (const radio of document.querySelectorAll('.segments input')) {
  radio.checked = radio.value === String(memory[radio.name]);
  radio.addEventListener('change', () => {
    remember({ [radio.name]: radio.name === 'quality' ? Number(radio.value) : radio.value });
    drawButton();
  });
}

$('#shortcut-command').textContent = `python3 ${ENGINE} get ""`;
setChosen(chosen);
hint('');
draw();

// Une nouvelle version arrive entière en arrière-plan : on l'affiche si personne n'a encore rien touché.
if ('serviceWorker' in navigator) {
  let calm = !!navigator.serviceWorker.controller;
  document.addEventListener('pointerdown', () => { calm = false; }, { once: true, capture: true });
  navigator.serviceWorker.addEventListener('controllerchange', () => { if (calm) location.reload(); calm = false; });
  navigator.serviceWorker.register('sw.js').catch(() => {});
}
