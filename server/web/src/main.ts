import { createApp } from 'vue'
import App from './App.vue'
import './styles.css'
import { router } from './router'

const app = createApp(App).use(router)
void router.isReady().then(() => app.mount('#app'))
