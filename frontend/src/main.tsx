import { createRoot } from 'react-dom/client';
import '@fontsource-variable/noto-sans-kr';
import './styles.css';
import './reference-workspace.css';
import './chat.css';
import App from './App';

createRoot(document.getElementById('root')!).render(<App />);
