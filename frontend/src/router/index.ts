import { createRouter, createWebHistory } from 'vue-router'

import Overview from '@/views/Overview.vue'
import WorkbenchView from '@/views/WorkbenchView.vue'
import ZoneExchangeView from '@/views/ZoneExchangeView.vue'

const router = createRouter({
  history: createWebHistory(),
  routes: [
    { path: '/', name: 'overview', component: Overview },
    // 布置分区资料交换有专用领域页面，必须排在通用模块动态路由之前
    { path: '/zone_exchange', name: 'zone-exchange', component: ZoneExchangeView },
    { path: '/:moduleKey', name: 'module', component: WorkbenchView, props: true },
  ],
})

export default router
