import { defineConfig } from '@playwright/test';

export default defineConfig({
  testDir: './tests',
  globalSetup: './global-setup.ts',
  reporter: [['list']],
  use: { viewport: { width: 1280, height: 800 } },
  outputDir: './test-results',
});
