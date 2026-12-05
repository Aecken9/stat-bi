import { StrictMode } from 'react';
import { createRoot } from 'react-dom/client';
import App from './App.tsx';
import { GuidedTour } from './components/GuidedTour.tsx';
import './index.css';
import { applyThemeCssVars, theme } from './theme';

applyThemeCssVars(theme);

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <App />
    <GuidedTour />
  </StrictMode>,
);
