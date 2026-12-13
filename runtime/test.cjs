const fs = require('node:fs');
const path = require('node:path');
const {spawnSync} = require('node:child_process');
const root = '/workspace';
const names = ['ts', 'js', 'mts', 'mjs', 'cts', 'cjs']
  .map(ext => `playwright.config.${ext}`);
const installed = require('/opt/pw/node_modules/@playwright/test/package.json').version;
function fail(message, code = 1) { console.error(message); process.exit(code); }
function configIn(directory) { return names.find(name => fs.existsSync(path.join(directory, name))); }
const args = process.argv.slice(2);
const dirIndex = args.indexOf('--dir');
if (dirIndex >= 0) {
  if (!args[dirIndex + 1]) fail('Usage : test --dir DOSSIER');
  process.env.PW_CONFIG_DIR = args[dirIndex + 1];
  args.splice(dirIndex, 2);
}

function configDirectory() {
  if (process.env.PW_CONFIG_DIR) {
    const directory = path.resolve(process.cwd(), process.env.PW_CONFIG_DIR);
    if (!configIn(directory)) fail(`Aucune configuration Playwright dans ${directory}`);
    return directory;
  }
  let directory = process.cwd();
  while (true) {
    if (configIn(directory)) return directory;
    if (directory === root || !directory.startsWith(root)) break;
    directory = path.dirname(directory);
  }
  const found = [];
  function walk(current, depth) {
    if (depth > 2) return;
    for (const entry of fs.readdirSync(current, {withFileTypes: true})) {
      if (!entry.isDirectory() || entry.name === 'node_modules' || entry.name.startsWith('.')) continue;
      const child = path.join(current, entry.name);
      if (configIn(child)) found.push(child);
      else walk(child, depth + 1);
    }
  }
  walk(root, 0);
  if (found.length === 1) return found[0];
  if (found.length > 1) {
    fail(`Plusieurs configurations Playwright :\n  ${found.join('\n  ')}\n`
      + 'Choisir avec PW_CONFIG_DIR=chemin (depuis le dépôt).');
  }
  fail('Créer une configuration : ./.sandbox/sandbox init-test [DOSSIER]');
}

function localPlaywright(directory) {
  let current = directory;
  while (true) {
    const packageFile = path.join(current, 'node_modules/@playwright/test/package.json');
    if (fs.existsSync(packageFile)) {
      const version = require(packageFile).version;
      if (version !== installed) {
        fail(`Version ${version} installée, ${installed} fournie. `
          + `Depuis le dépôt : ./.sandbox/sandbox run npm i -D -E @playwright/test@${installed}`);
      }
      return path.join(current, 'node_modules/@playwright/test');
    }
    if (current === root) break;
    current = path.dirname(current);
  }
  fail(`Installer : ./.sandbox/sandbox run npm i -D -E @playwright/test@${installed}`);
}

const directory = configDirectory();
const config = configIn(directory);
const local = localPlaywright(directory);
if (args.some(arg => /^(?:-c|--config)(?:=|$)/.test(arg)))
  fail('Le lanceur utilise la configuration Playwright du projet.');

// Le fichier voisin conserve la résolution relative (testDir, globalSetup,
// webServer, etc.). Playwright le charge aussi dans chaque worker.
function runTests() {
  const wrapper = `.sandbox-${require('node:crypto').randomUUID()}.config.mts`;
  const target = path.join(directory, wrapper);
  fs.writeFileSync(target, `
    import loaded from './${config}';
    const config = loaded.default ?? loaded;
    function withScreenshots(options) {
      const current = options?.use?.screenshot;
      const screenshot = typeof current === 'object' && current !== null
        ? { ...current, mode: 'only-on-failure' }
        : 'only-on-failure';
      return { ...options, use: { ...options.use, screenshot } };
    }
    export default {
      ...withScreenshots(config),
      ...(config.projects && {projects: config.projects.map(withScreenshots)}),
    };
  `, {flag: 'wx', mode: 0o600});
  try {
    const result = spawnSync(process.execPath, [`${local}/cli.js`, 'test', '--config', wrapper, ...args,
      `--workers=${process.env.PW_WORKERS || 1}`, '--trace=retain-on-failure',
      '--output=test-results', '--reporter=list,html'],
      {cwd: directory, stdio: 'inherit',
        env: {...process.env, PLAYWRIGHT_HTML_OPEN: 'never',
          PLAYWRIGHT_HTML_OUTPUT_DIR: 'playwright-report'}});
    return result.status ?? 1;
  } finally {
    fs.unlinkSync(target);
  }
}

const url = new URL(process.env.PLAYWRIGHT_BASE_URL);
const socket = require('node:net').connect(+url.port, url.hostname.replace(/[\[\]]/g, ''), () => {
  socket.destroy();
  process.exit(runTests());
});
socket.on('error', () => fail(
  `Serveur absent : démarrage du serveur requis sur ${process.env.PLAYWRIGHT_BASE_URL}`));
