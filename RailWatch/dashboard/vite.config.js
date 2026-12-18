import { defineConfig } from 'vite';
export default defineConfig({
  server: {
    proxy: Object.fromEntries(['/reports','/schedule','/images','/fleet','/clock','/heartbeat','/analyze','/health']
      .map(path => [path, 'http://127.0.0.1:8000']))
  }
});
