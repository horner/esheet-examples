import { fileURLToPath } from 'node:url';
import { defineConfig } from 'vite';

export default defineConfig({
  root: fileURLToPath(new URL('.', import.meta.url)),
  plugins: [
    {
      name: 'watch-form-sources',
      configureServer(server) {
        server.watcher.add(
          ['forms', 'catalog'].map((dir) =>
            fileURLToPath(new URL('../' + dir, import.meta.url))
          )
        );
      },
    },
  ],
  server: {
    host: '127.0.0.1',
    port: 42397,
    watch: { usePolling: true, interval: 700 },
    fs: { allow: [fileURLToPath(new URL('..', import.meta.url))] },
  },
});
