// Tests de l'interface sur iPhone émulé : node tests/test_app.js [dossier de captures]
const { chromium, devices } = require('playwright');
const assert = require('node:assert/strict');
const fs = require('node:fs'), http = require('node:http'), path = require('node:path');

const ROOT = path.join(__dirname, '..', 'docs');
const SHOTS = process.argv[2];
const TYPES = { '.html': 'text/html', '.js': 'text/javascript', '.css': 'text/css', '.png': 'image/png', '.webmanifest': 'application/manifest+json' };
let silent = false; // réseau qui ne répond jamais
let version = 1, slowScript = 0, staleScript = false, staleServed = 0; // staleScript : le cache de GitHub sert l'ancien
const publish = (file, text) => {
  if (file === 'app.js' && staleScript) staleServed++;
  const served = `pellicule-${file === 'app.js' && staleScript ? version - 1 : version}`;
  return text.replace('pellicule-dev', served) + (file === 'app.js' ? `\nwindow.scriptVersion = '${served}';` : '');
};
const server = http.createServer((request, reply) => {
  if (silent) return;
  const file = path.join(ROOT, request.url.replace(/^\/pellicule\/?/, '').split('?')[0] || 'index.html');
  if (!file.startsWith(ROOT) || !fs.existsSync(file)) return reply.writeHead(404).end();
  const name = path.basename(file);
  const body = /\.(js|html|css)$/.test(name) ? publish(name, fs.readFileSync(file, 'utf8')) : fs.readFileSync(file);
  setTimeout(() => reply.writeHead(200, { 'content-type': TYPES[path.extname(file)] || 'text/plain' }).end(body), name === 'app.js' ? slowScript : 0);
});
const THUMB = (n) => `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 320 180"><rect width="320" height="180" fill="hsl(${n} 35% 38%)"/><circle cx="230" cy="70" r="34" fill="hsl(${n + 40} 60% 70%)"/><path d="M0 180 110 80l90 100z" fill="hsl(${n} 40% 24%)"/></svg>`;

const TITLES = { 'aqz-KE-bpKQ': 'Big Buck Bunny 60fps 4K - Official Blender Foundation Short Film', '-abcDEF_123': 'Un Short filmé à la verticale' };

// Ce que fait a-Shell avec un lien ashell: (SceneDelegate.swift)
const ashellLines = (url) => decodeURIComponent(url.replace(/^ashell:(\/\/)?/, '')).split('\n');

(async () => {
  await new Promise((done) => server.listen(0, done));
  const base = `http://localhost:${server.address().port}/pellicule/`;
  const browser = await chromium.launch();
  const errors = [];

  async function open(device, options = {}, memory) {
    const context = await browser.newContext({ ...devices[device], serviceWorkers: 'block', ...options, permissions: ['clipboard-read', 'clipboard-write'] });
    if (memory) await context.addInitScript((m) => { if (!localStorage.pellicule) localStorage.pellicule = JSON.stringify(m); }, memory);
    await context.route('https://i.ytimg.com/**', (route) => {
      const id = route.request().url().split('/')[4];
      return route.fulfill({ contentType: 'image/svg+xml', body: THUMB([...id].reduce((a, c) => a + c.charCodeAt(0) * 7, 0) % 360) });
    });
    await context.route('https://www.youtube.com/oembed**', (route) => {
      const title = TITLES[new URL(route.request().url()).searchParams.get('url').slice(-11)];
      return title ? route.fulfill({ json: { title }, headers: { 'access-control-allow-origin': '*' } })
        : route.fulfill({ status: 403, body: 'Forbidden', headers: { 'access-control-allow-origin': '*' } });
    });
    const page = await context.newPage();
    await page.clock.install();
    page.on('console', (m) => m.type() === 'error' && !/ashell|403/.test(m.text()) && errors.push(m.text()));
    page.on('pageerror', (e) => errors.push(e.message));
    // Chromium n'ouvre pas ashell: ; on note le lien demandé.
    const cdp = await context.newCDPSession(page);
    await cdp.send('Page.enable');
    page.opened = [];
    cdp.on('Page.frameRequestedNavigation', (e) => page.opened.push(e.url));
    await page.goto(base);
    return page;
  }
  const shot = async (page, name) => SHOTS && page.screenshot({ path: path.join(SHOTS, `${name}.png`) });
  const opened = async (page) => {
    for (let i = 0; i < 40 && !page.opened.length; i++) await page.waitForTimeout(50);
    return page.opened.pop();
  };
  // iOS cache la page quand a-Shell passe devant, puis la montre au retour.
  const leaveAndReturn = (page) => page.evaluate(() => {
    for (const state of ['hidden', 'visible']) {
      Object.defineProperty(document, 'visibilityState', { value: state, configurable: true });
      document.dispatchEvent(new Event('visibilitychange'));
    }
  });
  const ready = { ready: true, home: true, ashell: true };

  // 1. Première ouverture, dans l'ordre
  let page = await open('iPhone 15');
  const step = () => page.locator('.step:visible').getAttribute('id');
  assert.equal(await step(), 'step-home');
  assert.ok(await page.locator('#back').isHidden());
  await shot(page, '1-accueil');
  // Police fixe : celle du système change d'un ordinateur à l'autre
  const spare = await page.evaluate(() => {
    document.body.style.fontFamily = 'Arial';
    const room = innerHeight - document.querySelector('#setup .step:not([hidden]) .link').getBoundingClientRect().bottom;
    document.body.style.fontFamily = '';
    return room;
  });
  assert.ok(spare >= 0, `étape 1 : le dernier bouton dépasse de ${-spare} px`);
  await page.getByRole('button', { name: "Continuer sans l’icône" }).click();
  assert.match(await page.getByRole('link', { name: "Ouvrir l’App Store" }).getAttribute('href'), /id1543537943$/);
  await shot(page, '2-ashell');
  await page.getByRole('button', { name: 'Retour' }).click();
  assert.equal(await step(), 'step-home');
  await page.getByRole('button', { name: "Continuer sans l’icône" }).click();
  await page.getByRole('button', { name: "C’est installé" }).click();
  assert.equal(await page.locator('#progress').textContent(), 'Étape 3 sur 3');
  const place = await page.getByRole('button', { name: 'Installer le moteur' }).boundingBox();
  assert.ok(await page.locator('[data-action=ready]').isHidden());
  await shot(page, '3-moteur');
  await page.getByRole('button', { name: 'Installer le moteur' }).click();
  const install = await opened(page);
  assert.deepEqual(ashellLines(install), [
    `curl -fsSL --connect-timeout 10 -m 60 ${base}pellicule.py -o ~/Documents/pellicule-neuf.py`,
    `python3 ~/Documents/pellicule-neuf.py install ${base}pellicule.py`,
  ]);
  await page.getByText('touche «\u00a0Ouvrir').first().waitFor();
  await shot(page, '3-moteur-envoye');
  // Rien ne bouge sous le doigt : un double appui ne valide pas l'étape par erreur
  assert.deepEqual(await page.getByRole('button', { name: 'Installer le moteur' }).boundingBox(), place);
  // Un appui pendant que le message est affiché ne doit pas tomber à côté
  await page.getByRole('button', { name: /^Oui, j’ai lu/ }).click();
  await page.locator('#app').waitFor({ timeout: 2000 });
  await page.evaluate(() => { remember({ ready: false }); draw(); });
  await page.getByRole('button', { name: 'Installer le moteur' }).click();
  await opened(page);
  await leaveAndReturn(page);
  assert.equal(await page.locator('#step-engine .install-notice').textContent(), '');
  await page.reload(); // iOS recharge souvent la page au retour
  await page.getByRole('button', { name: /^Oui, j’ai lu/ }).click();
  await shot(page, '4-vide');
  assert.ok(await page.locator('#go').isDisabled());

  // 2. Mêmes liens que le moteur
  for (const [text, expected] of JSON.parse(fs.readFileSync(path.join(__dirname, 'liens.json')))) {
    assert.deepEqual(await page.evaluate((t) => videoLinks(t), text), expected, text);
  }

  // 3. Coller, choisir la qualité, télécharger
  await page.evaluate(() => navigator.clipboard.writeText('https://youtu.be/aqz-KE-bpKQ?si=x'));
  await page.getByRole('button', { name: 'Coller' }).click();
  await page.locator('#videos.single').getByText('Big Buck Bunny').waitFor();
  assert.equal(await page.locator('#links').inputValue(), '');
  await page.waitForTimeout(300);
  await shot(page, '5-un-lien');
  await page.evaluate(() => navigator.clipboard.writeText('https://youtube.com/shorts/-abcDEF_123'));
  await page.getByRole('button', { name: 'Coller' }).click();
  await page.getByText('Télécharger 2 vidéos').waitFor();
  await page.reload(); // iOS recharge la page si on part chercher un autre lien
  await page.locator('[value="720"]').check();
  await page.waitForTimeout(300);
  await shot(page, '6-deux-liens');
  await page.locator('#go').click();
  const get = await opened(page);
  assert.deepEqual(ashellLines(get), ['python3 ~/Documents/pellicule.py get -q 720 ids:aqz-KE-bpKQ,-abcDEF_123']);
  // Tant que a-Shell n'est pas ouvert, les liens restent là
  assert.equal(await page.locator('#videos li').count(), 2);
  await leaveAndReturn(page);
  assert.ok(await page.locator('#videos').isHidden());
  assert.equal(await page.locator('#history li').count(), 2);
  await page.waitForTimeout(200);
  await shot(page, '7-envoye');

  // 4. Au retour, pas de fausse alerte. a-Shell absent : on le dit, sans perdre le lien
  await page.clock.fastForward(9000);
  assert.match(await page.locator('#notice').textContent(), /^Envoyé/);
  await page.locator('#links').fill('https://youtu.be/privee_1234');
  await page.getByText('Vidéo privée ou introuvable').waitFor();
  await page.locator('#go').click();
  await page.clock.fastForward(9000);
  await page.getByText('Vérifie que a-Shell mini est installé').waitFor();
  // Partir vérifier dans l'App Store n'est pas un envoi réussi
  await leaveAndReturn(page);
  assert.match(await page.locator('#notice').textContent(), /^Si a-Shell/);
  assert.equal(await page.locator('#videos li').count(), 1);
  // « Annuler » dans la question d'iOS, ajout d'un lien, détour par YouTube : rien ne se perd
  await page.locator('#go').click();
  await page.locator('#links').fill('https://youtu.be/aqz-KE-bpKQ');
  await leaveAndReturn(page);
  assert.equal(await page.locator('#videos li').count(), 2);
  await page.locator('#notice').waitFor({ state: 'hidden' });
  // Lien déjà là, presse-papiers vide : on le dit
  await page.locator('#links').fill('https://youtu.be/aqz-KE-bpKQ');
  await page.getByText('Déjà dans la liste').waitFor();
  await page.evaluate(() => navigator.clipboard.writeText(''));
  await page.getByRole('button', { name: 'Coller' }).click();
  await page.getByText('Rien à coller').waitFor();

  // 5. Mémoire, reprise, retrait, frappe au clavier, erreurs
  await page.reload();
  for (let left = 2; left; left--) await page.getByRole('button', { name: 'Retirer la vidéo 1' }).click();
  assert.ok(await page.locator('[value="720"]').isChecked());
  await page.getByRole('button', { name: /^Reprendre : Big Buck/ }).first().click();
  assert.equal(await page.locator('#videos li').count(), 1);
  await page.getByRole('button', { name: 'Retirer la vidéo 1' }).click();
  assert.ok(await page.locator('#go').isDisabled());
  await page.evaluate(() => navigator.clipboard.writeText(''));
  await page.getByRole('button', { name: 'Coller' }).click();
  await page.getByText('Rien à coller').waitFor();
  await page.locator('#links').pressSequentially('https://youtu.be/aqz-KE-bpKQ?si=abc');
  assert.equal(await page.locator('#links').inputValue(), 'https://youtu.be/aqz-KE-bpKQ?si=abc');
  await page.keyboard.press('Enter');
  assert.equal(await page.locator('#videos li').count(), 1);
  await page.getByRole('button', { name: 'Retirer la vidéo 1' }).click();
  await page.locator('#links').fill('https://www.youtube.com/playlist?list=PL123');
  await page.getByText('C’est une playlist').waitFor();
  await shot(page, '8-erreur');

  // 6. MP3 et autres sites : une ligne met à jour un ancien moteur, l'adresse passe en base64
  await page.reload();
  await page.locator('[value="mp3"]').check();
  assert.ok(await page.locator('#quality').isHidden());
  await page.locator('#links').fill('https://youtu.be/aqz-KE-bpKQ');
  await page.getByText('Télécharger dans Fichiers').waitFor();
  const post = 'https://x.com/nasa/status/123?s=46&t=a;b$(id)`é';
  await page.locator('#links').fill(post);
  await page.getByText('X · @nasa').waitFor();
  await page.getByText('Télécharger 2 MP3').waitFor();
  await page.waitForTimeout(300);
  await shot(page, '11-mp3');
  await page.locator('#go').click();
  const sound = await opened(page);
  const [update, command, ...rest] = ashellLines(sound);
  assert.deepEqual([update, rest], ['python3 ~/Documents/pellicule.py update 2', []]);
  assert.match(command, /^python3 ~\/Documents\/pellicule\.py get -f mp3 liens:[\w-]+$/);
  assert.equal(Buffer.from(command.split(':')[1], 'base64url').toString(), `https://youtu.be/aqz-KE-bpKQ\n${post}`);
  await leaveAndReturn(page);
  await page.getByText('Le MP3 est dans Fichiers').waitFor();
  await page.reload(); // le choix est gardé
  assert.ok(await page.locator('[value="mp3"]').isChecked());
  await page.locator('[value="mp4"]').check();
  assert.ok(await page.locator('#quality').isVisible());
  for (const url of ['https://www.tiktok.com/@nom/video/12', 'https://www.instagram.com/reel/Chunk8-jurw/?igsh=x', 'https://www.exemple.fr/actu/ma-video?x=1']) await page.locator('#links').fill(url);
  assert.deepEqual(await page.locator('#videos .title').allTextContents(), ['TikTok · @nom', 'Instagram · Chunk8-jurw', 'exemple.fr/actu/ma-video']);
  await page.waitForTimeout(300);
  await shot(page, '12-sites');
  await page.locator('#go').click();
  assert.match(ashellLines(await opened(page))[1], / get -q 720 liens:[\w-]+$/);
  await leaveAndReturn(page);
  await page.locator('#links').fill('https://www.youtube.com/@chaine');
  await page.getByText('Ce lien YouTube n’est pas celui d’une vidéo').waitFor();
  await page.locator('#links').fill('bonjour à tous');
  await page.getByText('Pas de lien dans ce texte').waitFor();

  // 7. Aide
  await page.getByRole('button', { name: 'Aide' }).click();
  assert.equal(await page.locator('#shortcut-command').textContent(), 'python3 ~/Documents/pellicule.py get ""');
  await page.waitForTimeout(400); // la feuille monte
  await shot(page, '9-aide');

  // 8. Hors ligne ou réseau muet : l'app s'ouvre quand même
  page = await open('iPhone 15', { serviceWorkers: 'allow' }, ready);
  await page.evaluate(() => navigator.serviceWorker.ready);
  await page.waitForFunction(async () => (await (await caches.open('pellicule-1')).keys()).length >= 7);
  // Nouvelle version en ligne, script lent : jamais de mélange, et la nouvelle finit par s'afficher
  const versions = () => page.evaluate(() => [document.documentElement.dataset.version, window.scriptVersion]);
  version = 2; slowScript = 1500;
  await page.goto(base);
  assert.deepEqual(await versions(), ['pellicule-1', 'pellicule-1']);
  const updated = (name) => page.waitForFunction((v) => document.documentElement.dataset.version === v && window.scriptVersion === v, name, { timeout: 9000 });
  await updated('pellicule-2');
  assert.ok(await page.locator('#app').isVisible());
  slowScript = 0;
  // Lot incohérent : refusé, l'app garde sa version, puis se met à jour une fois le lot complet
  version = 3; staleScript = true;
  for (let i = 0; i < 2; i++) {
    const before = staleServed;
    await page.goto(base);
    for (let wait = 0; wait < 80 && staleServed === before; wait++) await page.waitForTimeout(100);
    assert.ok(staleServed > before, "l'ancien script doit avoir été servi");
    await page.waitForTimeout(500);
    assert.deepEqual(await versions(), ['pellicule-2', 'pellicule-2']);
  }
  staleScript = false;
  await page.goto(base);
  await updated('pellicule-3');
  silent = true;
  await page.goto(base, { timeout: 15000, waitUntil: 'domcontentloaded' });
  await page.locator('#app').waitFor({ timeout: 8000 });
  silent = false;

  // 9. Installation sur petit écran : les boutons restent atteignables
  page = await open('iPhone SE', {}, { home: true, ashell: true, sent: true });
  await page.locator('[data-action=ready]').scrollIntoViewIfNeeded();
  await shot(page, '10-petit-moteur');
  await page.locator('[data-action=ready]').click();

  // 10. Mode sombre, petit écran, texte agrandi : rien ne déborde
  for (const [device, options, name] of [['iPhone 15', { colorScheme: 'dark' }, 'sombre'], ['iPhone SE', {}, 'petit'], ['iPhone 15 Pro Max', {}, 'grand'], ['iPhone 15 landscape', {}, 'paysage']]) {
    page = await open(device, options, ready);
    await page.locator('#links').fill('https://youtu.be/aqz-KE-bpKQ');
    await page.waitForTimeout(300);
    await shot(page, `10-${name}`);
    if (name === 'petit') await page.evaluate(() => { document.documentElement.style.fontSize = '150%'; });
    if (name === 'petit') await shot(page, '10-petit-texte-agrandi');
    const title = await page.locator('#videos .title').evaluate((node) => node.clientHeight / parseFloat(getComputedStyle(node).lineHeight));
    assert.ok(title < 2.1, `${name} : titre de ${title} lignes`);
    const overflow = await page.evaluate(() => document.documentElement.scrollWidth - innerWidth);
    assert.ok(overflow <= 0, `${name} déborde de ${overflow}px`);
    const { x, width } = await page.locator('#videos li').boundingBox();
    assert.ok(x >= 0 && x + width <= page.viewportSize().width, `${name} : vignette coupée`);
  }

  assert.deepEqual(errors, []);
  await browser.close();
  server.closeAllConnections();
  server.close();
  console.log('Interface : tout est bon.');
  if (process.env.PRINT_LINKS) console.log(JSON.stringify({ install, get, sound }));
})().catch((error) => { console.error(error); process.exit(1); });
