import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';
import {readdir,readFile,writeFile} from 'node:fs/promises';
import {brotliCompressSync,gzipSync,constants} from 'node:zlib';
import {resolve} from 'node:path';
const compression = {name:'public-static-compression',apply:'build',async closeBundle(){
  const dir=resolve('../app/static/workspace/assets');
  for(const name of await readdir(dir)){if(!/\.(js|css|svg|json)$/.test(name))continue;
    const file=resolve(dir,name),data=await readFile(file);
    if(data.length<1024)continue;
    await writeFile(file+'.br',brotliCompressSync(data,{params:{[constants.BROTLI_PARAM_QUALITY]:8}}));
    await writeFile(file+'.gz',gzipSync(data,{level:9}));
  }
}};
export default defineConfig({
  plugins: [react(),compression],
  base: '/workspace-assets/',
  build: { outDir: '../app/static/workspace', emptyOutDir: true, rollupOptions: { output: { manualChunks(id) { if(id.includes('node_modules/@codemirror') || id.includes('node_modules/@lezer') || id.includes('node_modules/@uiw')) return 'editor'; if(id.includes('node_modules/react')) return 'react'; } } } },
  server: { proxy: Object.fromEntries(['/auth','/connections','/workspace','/agent','/health','/settings','/rooms','/providers','/mutations','/api-keys','/jobs','/analytics','/dashboard','/files'].map(path => [path, 'http://127.0.0.1:8000'])) },
});
