import { StrictMode } from 'react';
import { createRoot } from 'react-dom/client';
import { Provider } from 'react-redux';

import { App } from '@/App';
import { installClientLog } from '@/clientLog';
import { store } from '@/store';
import '@/styles.css';

installClientLog();
document.addEventListener('contextmenu', event => {
  const target = event.target;
  if (
    target instanceof Element &&
    target.closest('input, textarea, [contenteditable="true"]')
  ) {
    return;
  }
  event.preventDefault();
});

const root = document.getElementById('root');
if (root) {
  createRoot(root).render(
    <StrictMode>
      <Provider store={store}>
        <App />
      </Provider>
    </StrictMode>,
  );
}
