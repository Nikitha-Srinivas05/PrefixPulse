import { createRoot } from 'react-dom/client'
import { App } from './App'
import { install } from './browser'
import './style.css'
if ((import.meta as any).env.MODE === 'pages') install()
createRoot(document.getElementById('root')!).render(<App />)
