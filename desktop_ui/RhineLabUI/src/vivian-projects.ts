type Project = { title: string; directory: string; compat: boolean };
declare global {
  interface Window {
    vivianCatalog?: { projects: Project[]; focus: number };
    chrome?: { webview?: { postMessage(message: string): void } };
  }
}
export const catalog = window.vivianCatalog;
export function desktopAction(action: string) {
  window.chrome?.webview?.postMessage(action);
}
