import { defineConfig } from 'vite';

const backend = process.env.WORLD_API ?? 'http://127.0.0.1:8000';
const proxy = {
  '/health': { target: backend },
  '/ws': { target: backend, ws: true },
  '/api/v1': { target: backend, ws: true }
};

export default defineConfig({
  server: { proxy, strictPort: true },
  preview: { proxy, strictPort: true },
  build: { chunkSizeWarningLimit: 1600 }
});
