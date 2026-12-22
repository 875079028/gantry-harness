import react from '@vitejs/plugin-react';
import { defineConfig } from 'vite';

export default defineConfig({
  plugins: [react()],
  build: {
    // 关闭 sourcemap 与 gzip 体积统计，降低构建期 CPU/内存峰值
    sourcemap: false,
    reportCompressedSize: false,
    rollupOptions: {
      // 限制文件操作并发数（默认 1000），避免小内存机器 IO/内存抖动
      maxParallelFileOps: 100,
      output: {
        manualChunks: {
          react: ['react', 'react-dom', 'react-router-dom'],
          antd: ['antd', '@ant-design/icons', '@ant-design/x'],
          markdown: ['react-markdown', 'remark-gfm', 'rehype-highlight', 'highlight.js'],
        },
      },
    },
  },
  server: {
    port: 5173,
    proxy: {
      '/api': {
        target: 'http://localhost:8000',
        changeOrigin: true,
      },
    },
  },
});