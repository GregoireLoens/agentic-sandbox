const { defineConfig } = require('@playwright/test');
const server = process.env.HTTPS_PROXY;
module.exports = defineConfig({
  use: {
    browserName: 'chromium',
    baseURL: process.env.PLAYWRIGHT_BASE_URL,
    screenshot: 'only-on-failure',
    proxy: server ? {server, bypass: 'localhost,127.0.0.1'} : undefined,
  },
});
