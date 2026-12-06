import { defineConfig } from 'vite'
import vue from '@vitejs/plugin-vue'

// 本地开发直连 8000 端口的演示服务；真正合入仓库时由分支五的统一配置替换。
export default defineConfig({
  plugins: [vue()],
  server: {
    port: 5174,
    proxy: {
      '/api': {
        target: 'http://127.0.0.1:8000',
        changeOrigin: true,
        ws: true,
      },
    },
  },
})
