// JavaScript d'a-Shell simulé avec Node : node moteur.js DOSSIER. Répond aux demandes de « jsc ».
const fs = require('fs');
const vm = require('vm');
const folder = process.argv[2];
const page = vm.createContext({
  atob, btoa, WebAssembly,
  jsc: {
    readFileBase64: (path) => fs.readFileSync(path).toString('base64'),
    writeFileBase64: (path, text) => { fs.writeFileSync(path, Buffer.from(text, 'base64')); },
  },
});
setInterval(() => {
  for (const name of fs.readdirSync(folder).filter((file) => file.endsWith('.req'))) {
    const request = `${folder}/${name}`;
    let answer = '';
    try { vm.runInContext(fs.readFileSync(fs.readFileSync(request, 'utf8'), 'utf8'), page); } catch (error) { answer = `jsc: Error ${error}\n`; }
    fs.unlinkSync(request);
    fs.writeFileSync(request.replace('.req', '.tmp'), answer);
    fs.renameSync(request.replace('.req', '.tmp'), request.replace('.req', '.res'));
  }
}, 10);
