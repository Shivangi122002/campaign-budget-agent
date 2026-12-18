import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';

// In development every /api request is proxied to the Python backend (code/api/server.py).
// Override the target with API_TARGET=http://host:port npm run dev
export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    proxy: {
      '/api': { target: process.env.API_TARGET || 'http://127.0.0.1:8000', changeOrigin: true },
    },
  },
});
