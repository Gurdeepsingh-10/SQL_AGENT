import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';
export default defineConfig({
  plugins: [react()],
  base: '/workspace-assets/',
  build: { outDir: '../app/static/workspace', emptyOutDir: true, rollupOptions: { output: { manualChunks(id) { if(id.includes('node_modules/@codemirror') || id.includes('node_modules/@lezer') || id.includes('node_modules/@uiw')) return 'editor'; if(id.includes('node_modules/react')) return 'react'; } } } },
  server: { proxy: Object.fromEntries(['/auth','/connections','/workspace','/agent','/health'].map(path => [path, 'http://127.0.0.1:8000'])) },
});
