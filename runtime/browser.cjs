const { chromium } = require('/opt/pw/node_modules/playwright');
const http = require('node:http');
const server = http.createServer((_, res) => res.end('<button onclick="this.textContent=42">Test</button>'));
server.listen(0, '127.0.0.1', async () => {
  let browser;
  try {
    const proxy = process.env.HTTPS_PROXY;
    browser = await chromium.launch(proxy ? {proxy: {server: proxy, bypass: '127.0.0.1,localhost'}} : {});
    const page = await browser.newPage();
    await page.goto(`http://127.0.0.1:${server.address().port}`);
    await page.click('button', {timeout: 5000});
    if (await page.textContent('button') !== '42') throw Error('DOM incorrect');
    let blocked = false;
    try {
      await page.goto('https://192.0.2.1/', {timeout: 3000});
    } catch { blocked = true; }
    if (!blocked) throw Error('Sortie navigateur inattendue');
    console.log(`Chromium ${browser.version()} : DOM, clic et refus réseau OK`);
  } finally {
    await browser?.close();
    server.close();
  }
});
