import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import './index.css'
import App from './App.tsx'
import Workspace from './workspace/Workspace.tsx'
import { stripTokenFromAddressBar } from './api'

stripTokenFromAddressBar()

// Keep the existing companion available while the workspace becomes the default.
const legacy = new URLSearchParams(window.location.search).get('companion') === 'legacy'

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    {legacy ? <App /> : <Workspace />}
  </StrictMode>,
)
