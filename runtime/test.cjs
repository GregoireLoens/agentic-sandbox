const fs = require('node:fs');
const {spawnSync} = require('node:child_process');
const version = require('/opt/pw/node_modules/@playwright/test/package.json').version;
const local = '/workspace/node_modules/@playwright/test';
function fail(message) { console.error(message); process.exit(1); }
if (!fs.existsSync(`${local}/package.json`) || require(`${local}/package.json`).version !== version)
  fail(`Installer : ./sandbox run npm i -D -E @playwright/test@${version}`);
const config = ['ts', 'js', 'mts', 'mjs', 'cts', 'cjs']
  .map(ext => `playwright.config.${ext}`).find(name => fs.existsSync(name));
if (!config)
  fail('Créer playwright.config.js : voir README.md (./sandbox init-test).');
const args = process.argv.slice(2);
if (args.some(arg => /^(?:-c|--config)(?:=|$)/.test(arg)))
  fail('Le lanceur utilise le fichier playwright.config.* du projet.');

// Le fichier voisin conserve la résolution relative (testDir, globalSetup,
// webServer, etc.). Playwright le charge aussi dans chaque worker.
function runTests() {
  const wrapper = `.sandbox-${require('node:crypto').randomUUID()}.config.mts`;
  fs.writeFileSync(wrapper, `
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
      `--workers=${process.env.PW_WORKERS}`, '--trace=retain-on-failure',
      '--output=test-results', '--reporter=list,html'],
      {stdio: 'inherit', env: {...process.env, PLAYWRIGHT_HTML_OPEN: 'never', PLAYWRIGHT_HTML_OUTPUT_DIR:'playwright-report'}});
    return result.status ?? 1;
  } finally {
    fs.unlinkSync(wrapper);
  }
}
const url = new URL(process.env.PLAYWRIGHT_BASE_URL);
const socket = require('node:net').connect(+url.port, url.hostname.replace(/[\[\]]/g,''), () => {
  socket.destroy();
  process.exit(runTests());
});
socket.on('error', () => fail(`Serveur absent : ./sandbox run npm run dev -- --host 0.0.0.0 --port ${url.port}`));
