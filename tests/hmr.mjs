// À lancer depuis l'hôte sur le port de prévisualisation d'une instance
// de test, après démarrage de Vite dans /run/opencode/vite-test.
import {execFileSync} from 'node:child_process';
import assert from 'node:assert/strict';
const origin = `127.0.0.1:${process.env.HMR_PORT || process.env.PORT || 3000}`;
const client = await (await fetch(`http://${origin}/@vite/client`)).text();
const token = client.match(/const wsToken\s*=\s*"([^"]+)"/)?.[1];
assert.ok(token, 'Jeton WebSocket de Vite introuvable');
const ws = new WebSocket(`ws://${origin}/?token=${token}`, 'vite-hmr');
const timeout = setTimeout(() => { throw Error('Aucun rechargement reçu'); }, 10000);
ws.onmessage = ({data}) => {
  const {type} = JSON.parse(data);
  if (type === 'connected') {
    const project = process.argv[2];
    execFileSync('./sandbox', project
      ? ['-p', project, 'run', 'touch', 'index.html']
      : ['run', 'sh', '-ec', 'echo "<p>après</p>" > /run/opencode/vite-test/index.html']);
  } else if (type === 'full-reload' || type === 'update') {
    clearTimeout(timeout);
    console.log('Vite WebSocket :', type);
    ws.close();
  }
};
