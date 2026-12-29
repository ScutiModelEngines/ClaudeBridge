import {createApp} from 'vue'
import App from './App.vue'
import {live} from './api/api'
import {createStore} from './store/store'
import {FakeKey, StoreKey, TransportKey} from './store/types'
import {trackPressFocus} from './ui/press-focus'

import '@fontsource-variable/inter'
import './styles/base.css'
import './styles/tabs.css'
import './styles/start-form.css'
import './styles/workspace.css'
import './styles/message.css'
import './styles/composer.css'
import './styles/dialog.css'
import './styles/menu.css'
import './styles/narrow.css'
import './styles/press-feedback.css'
import './styles/view-transitions.css'
import './styles/transcript.css'
import './styles/live-run.css'
import './styles/sliding-marks.css'
import './styles/panel.css'
import './styles/sidebar.css'
import './styles/settings.css'
import './styles/connections.css'
import './styles/mcp.css'
import './styles/folder.css'
import './styles/sandbox.css'
import './styles/prompt-library.css'
import './styles/toasts.css'
import './styles/turns.css'
import './styles/empty-chat.css'
import './styles/phone.css'

// Not top-level await: the build targets browsers without it.
async function start() {
  const fake = new URLSearchParams(location.search).get('fake') === '1'
  const demo = fake ? (await import('./api/fake')).fake : undefined
  const transport = demo ?? live
  const store = createStore(transport)
  const app = createApp(App)
  app.provide(StoreKey, store).provide(TransportKey, transport).provide(FakeKey, fake)
  const root = app.mount('#app') as InstanceType<typeof App>
  await demo?.initDemo(store, root.chat)
}

trackPressFocus()
void start()
