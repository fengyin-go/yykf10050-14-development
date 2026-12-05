import { createRouter, createWebHistory } from 'vue-router'

import Overview from '@/views/Overview.vue'
import BacktestView from '@/views/BacktestView.vue'
import WorkbenchView from '@/views/WorkbenchView.vue'

const router = createRouter({
  history: createWebHistory(),
  routes: [
    { path: '/', name: 'overview', component: Overview },
    { path: '/backtest', name: 'backtest', component: BacktestView },
    { path: '/:moduleKey', name: 'module', component: WorkbenchView, props: true },
  ],
})

export default router
