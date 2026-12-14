import { createContext, useCallback, useContext, useEffect, useState, type AnchorHTMLAttributes, type ReactNode } from 'react';
import { routePath } from './model';
import type { Route } from './types';
const Context = createContext<{ route: Route | null; go: (path: Route) => void }>({ route: '/presets', go: () => undefined });
export function Router({ children }: { children: ReactNode }) {
  const [route, setRoute] = useState(() => routePath(window.location.pathname));
  const go = useCallback((path: Route) => {
    if (window.location.pathname !== path) window.history.pushState(null, '', path);
    setRoute(path);
    window.scrollTo({ top: 0, behavior: 'instant' });
  }, []);
  useEffect(() => {
    if (window.location.pathname === '/') window.history.replaceState(null, '', '/presets');
    const pop = () => setRoute(routePath(window.location.pathname));
    window.addEventListener('popstate', pop);
    return () => window.removeEventListener('popstate', pop);
  }, []);
  return <Context.Provider value={{ route, go }}>{children}</Context.Provider>;
}
export const useRouter = () => useContext(Context);
export function Link({ to, children, onClick, ...props }: AnchorHTMLAttributes<HTMLAnchorElement> & { to: Route }) {
  const { go } = useRouter();
  return <a href={to} {...props} onClick={event => {
    onClick?.(event);
    if (!event.defaultPrevented && event.button === 0 && !event.metaKey && !event.ctrlKey && !event.shiftKey && !event.altKey && props.target !== '_blank') {
      event.preventDefault(); go(to);
    }
  }}>{children}</a>;
}
