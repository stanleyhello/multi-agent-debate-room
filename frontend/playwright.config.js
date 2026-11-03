import { defineConfig } from '@playwright/test';

export default defineConfig({
  testDir: './tests',
  use: {
    baseURL: process.env.FRONTEND_URL || 'http://127.0.0.1:4173',
    storageState: {
      cookies: [],
      origins: [{
        origin: new URL(process.env.FRONTEND_URL || 'http://127.0.0.1:4173').origin,
        localStorage: [{ name: 'authed', value: '1' }], //need to set local storage for authed so playwright tests can bypass login screen
      }],
    },
  },
  webServer: process.env.FRONTEND_URL ? undefined : {
    command: 'npm run preview -- --port 4173',
    url: 'http://127.0.0.1:4173',
  },
});
