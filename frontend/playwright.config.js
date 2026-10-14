import { defineConfig } from '@playwright/test';

export default defineConfig({
  testDir: './tests',
  use: { baseURL: process.env.FRONTEND_URL || 'http://127.0.0.1:4173' },
  webServer: process.env.FRONTEND_URL ? undefined : {
    command: 'npm run preview -- --port 4173',
    url: 'http://127.0.0.1:4173',
  },
});
