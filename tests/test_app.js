// Tests de l'interface sur iPhone émulé : node tests/test_app.js [dossier de captures]
const { chromium, devices } = require('playwright');
const assert = require('node:assert/strict');
const fs = require('node:fs'), http = require('node:http'), path = require('node:path');

const ROOT = path.join(__dirname, '..', 'docs');
const SHOTS = process.argv[2];
const TYPES = { '.html': 'text/html', '.js': 'text/javascript', '.css': 'text/css', '.png': 'image/png', '.webmanifest': 'application/manifest+json' };
const server = http.createServer((request, reply) => {
  const file = path.join(ROOT, request.url.replace(/^\/pellicule\/?/, '').split('?')[0] || 'index.html');
  if (!file.startsWith(ROOT) || !fs.existsSync(file)) return reply.writeHead(404).end();
  reply.writeHead(200, { 'content-type': TYPES[path.extname(file)] || 'text/plain' }).end(fs.readFileSync(file));
});
const THUMB = (n) => `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 320 180"><rect width="320" height="180" fill="hsl(${n} 35% 38%)"/><circle cx="230" cy="70" r="34" fill="hsl(${n + 40} 60% 70%)"/><path d="M0 180 110 80l90 100z" fill="hsl(${n} 40% 24%)"/></svg>`;

// Ce que fait a-Shell avec un lien ashell: (SceneDelegate.swift)
const ashellLines = (url) => decodeURIComponent(url.replace(/^ashell:(\/\/)?/, '')).split('\n');

(async () => {
  await new Promise((done) => server.listen(0, done));
  const base = `http://localhost:${server.address().port}/pellicule/`;
  const browser = await chromium.launch();
  const errors = [];

  async function open(device, options = {}, memory) {
    const context = await browser.newContext({ ...devices[device], ...options, serviceWorkers: 'block', permissions: ['clipboard-read', 'clipboard-write'] });
    if (memory) await context.addInitScript((m) => { if (!localStorage.pellicule) localStorage.pellicule = JSON.stringify(m); }, memory);
    await context.route('https://i.ytimg.com/**', (route) => {
      const id = route.request().url().split('/')[4];
      return route.fulfill({ contentType: 'image/svg+xml', body: THUMB([...id].reduce((a, c) => a + c.charCodeAt(0) * 7, 0) % 360) });
    });
    const page = await context.newPage();
    page.on('console', (m) => m.type() === 'error' && !/ashell/.test(m.text()) && errors.push(m.text()));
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
  const ready = { ready: true, home: true, ashell: true };

  // 1. Première ouverture, dans l'ordre
  let page = await open('iPhone 15');
  assert.equal(await page.locator('.steps .current').getAttribute('id'), 'step-home');
  await shot(page, '1-accueil');
  await page.getByRole('button', { name: "Continuer sans l'icône" }).click();
  assert.match(await page.getByRole('link', { name: "Ouvrir l'App Store" }).getAttribute('href'), /id1543537943$/);
  await shot(page, '2-ashell');
  await page.getByRole('button', { name: "C'est installé" }).click();
  await page.getByRole('button', { name: 'Installer le moteur' }).click();
  const install = await opened(page);
  assert.deepEqual(ashellLines(install), [
    `curl -fsSL ${base}pellicule.py -o ~/Documents/pellicule.py`,
    'python3 ~/Documents/pellicule.py install',
  ]);
  await shot(page, '3-moteur');
  await page.getByRole('button', { name: "Oui, c'est prêt" }).click();
  await shot(page, '4-vide');
  assert.ok(await page.locator('#go').isDisabled());

  // 2. Mêmes liens que le moteur
  for (const [text, expected] of JSON.parse(fs.readFileSync(path.join(__dirname, 'liens.json')))) {
    assert.deepEqual(await page.evaluate((t) => videoIds(t), text), expected, text);
  }

  // 3. Coller, choisir la qualité, télécharger
  await page.evaluate(() => navigator.clipboard.writeText('https://youtu.be/aqz-KE-bpKQ?si=x'));
  await page.getByRole('button', { name: 'Coller' }).click();
  await page.locator('.frame:not(.blank)').waitFor();
  await page.waitForTimeout(150);
  await shot(page, '5-un-lien');
  await page.evaluate(() => navigator.clipboard.writeText('https://youtube.com/shorts/-abcDEF_123'));
  await page.getByRole('button', { name: 'Coller' }).click();
  await page.getByText('Télécharger 2 vidéos dans Photos').waitFor();
  await page.locator('[value="720"]').check();
  await page.waitForTimeout(150);
  await shot(page, '6-deux-liens');
  await page.locator('#go').click();
  const get = await opened(page);
  assert.deepEqual(ashellLines(get), ['python3 ~/Documents/pellicule.py get -q 720 ids:aqz-KE-bpKQ,-abcDEF_123']);
  assert.equal(await page.locator('#links').inputValue(), '');
  assert.equal(await page.locator('#history li').count(), 2);
  await shot(page, '7-envoye');

  // 4. a-Shell absent : on le dit
  await page.getByText('a-Shell ne s’est pas ouvert').waitFor({ timeout: 6000 });

  // 5. Mémoire, reprise, retrait, erreurs
  await page.reload();
  assert.ok(await page.locator('[value="720"]').isChecked());
  await page.getByRole('button', { name: 'Reprendre' }).first().click();
  assert.equal(await page.locator('.frame:not(.blank)').count(), 1);
  await page.getByRole('button', { name: 'Retirer la vidéo 1' }).click();
  assert.ok(await page.locator('#go').isDisabled());
  await page.locator('#links').fill('https://www.youtube.com/playlist?list=PL123');
  await page.getByText('C’est une playlist').waitFor();
  await shot(page, '8-erreur');

  // 6. Aide
  await page.getByRole('button', { name: 'Aide' }).click();
  assert.equal(await page.locator('#shortcut-command').textContent(), 'python3 ~/Documents/pellicule.py get ""');
  await shot(page, '9-aide');

  // 7. Mode sombre, petit écran, texte agrandi : rien ne déborde
  for (const [device, options, name] of [['iPhone 15', { colorScheme: 'dark' }, 'sombre'], ['iPhone SE', {}, 'petit'], ['iPhone 15 Pro Max', {}, 'grand'], ['iPhone 15 landscape', {}, 'paysage']]) {
    page = await open(device, options, ready);
    await page.locator('#links').fill('https://youtu.be/aqz-KE-bpKQ');
    await page.waitForTimeout(150);
    await shot(page, `10-${name}`);
    if (name === 'petit') await page.evaluate(() => { document.documentElement.style.fontSize = '150%'; });
    const overflow = await page.evaluate(() => document.documentElement.scrollWidth - innerWidth);
    assert.ok(overflow <= 0, `${name} déborde de ${overflow}px`);
  }

  assert.deepEqual(errors, []);
  await browser.close();
  server.close();
  console.log('Interface : tout est bon.');
  if (process.env.PRINT_LINKS) console.log(JSON.stringify({ install, get }));
})().catch((error) => { console.error(error); process.exit(1); });
