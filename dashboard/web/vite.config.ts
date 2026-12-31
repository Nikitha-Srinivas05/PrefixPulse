export default ({ mode }: { mode: string }) => ({
  // "pages" builds the serverless copy into site/, next to what viz.build_site wrote there
  ...(mode === 'pages' && { base: './', build: { outDir: '../../site', emptyOutDir: false }, worker: { format: 'es' } }),
  server: { proxy: { '/api': 'http://127.0.0.1:8000', '/ws': { target: 'ws://127.0.0.1:8000', ws: true } } },
})
