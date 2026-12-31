import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';
export default defineConfig({
  plugins: [react()],
  base: '/workspace-assets/',
  build: { outDir: '../app/static/workspace', emptyOutDir: true },
  server: { proxy: Object.fromEntries(['/auth','/connections','/workspace','/agent','/health'].map(path => [path, 'http://127.0.0.1:8000'])) },
});
