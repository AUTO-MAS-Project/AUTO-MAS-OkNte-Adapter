import { createApp } from 'vue'
import ScriptPanel from './ScriptPanel.vue'
import UserPanel from './UserPanel.vue'
import PlanPanel from './PlanPanel.vue'
import './panel.css'

const panels = { script: ScriptPanel, user: UserPanel, plan: PlanPanel }
const root = document.querySelector<HTMLElement>('#app')!
const page = root.dataset.page as keyof typeof panels
createApp(panels[page]).mount(root)
