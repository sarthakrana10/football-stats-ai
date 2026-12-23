import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'

// Loaded separately because the two pages have their own styles.
const { default: Page } = await (location.pathname.startsWith('/admin') ? import('./Admin.tsx') : import('./App.tsx'))

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <Page />
  </StrictMode>,
)
