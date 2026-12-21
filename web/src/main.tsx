import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import './index.css'
import Admin from './Admin.tsx'
import App from './App.tsx'
import DataHealth from './DataHealth.tsx'

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    {location.pathname.startsWith('/admin/data-health') ? <DataHealth /> : location.pathname.startsWith('/admin') ? <Admin /> : <App />}
  </StrictMode>,
)
