import {defineConfig} from '@playwright/test';
export default defineConfig({
  testDir: './e2e',
  timeout: 60000,
  retries: 0,
  use: {baseURL:'http://127.0.0.1:8080', headless:true, launchOptions:process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE?{executablePath:process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE}:undefined, screenshot:'only-on-failure'},
  reporter:'line',
});
