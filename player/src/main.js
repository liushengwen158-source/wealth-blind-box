import { createApp } from 'vue'
import ElementPlus from 'element-plus'
import zhCn from 'element-plus/es/locale/lang/zh-cn'
import * as ElementPlusIconsVue from '@element-plus/icons-vue'
import 'element-plus/dist/index.css'

import App from './App.vue'
import router from './router/index.js'
import './styles/global.css'
// 分支一的行情工作台样式（类名独立，和选手端令牌共用同一套 CSS 变量）
import './styles/market-global.css'

const app = createApp(App)

for (const [name, comp] of Object.entries(ElementPlusIconsVue)) {
  app.component(name, comp)
}

app.use(router)
app.use(ElementPlus, { locale: zhCn })
app.mount('#app')
