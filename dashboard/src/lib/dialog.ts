/** In-app notifications and dialogs (drawn by DialogHost) instead of the browser's alert/confirm/prompt windows. */
export type ToastKind = 'info' | 'success' | 'error';

interface ToastDetail { message: string; kind: ToastKind }
export interface ConfirmOptions { title?: string; confirmLabel?: string; cancelLabel?: string; danger?: boolean; multiline?: boolean; placeholder?: string }
export interface DialogDetail {
  type: 'confirm' | 'prompt';
  message: string;
  defaultValue?: string;
  options?: ConfirmOptions;
  resolve: (value: boolean | string | null) => void;
}

export const TOAST_EVENT = 'fssc:toast';
export const DIALOG_EVENT = 'fssc:dialog';
const ERR = /hata|başarısız|başlatılamadı|bağlanamadı|kaydedilemedi|uygulanamadı|ulaşılamadı|açılamadı|geri alınamadı|reddedildi|izin yok|bulunamadı|çalıştırılamadı|error|failed|could not|couldn't|cannot|can't|unable|not found|denied|rejected|fehler|fehlgeschlagen|konnte nicht|nicht gefunden|abgelehnt|no se pudo|fall[oó]|no encontrad|denegad|rechazad/i;

let hostMounted = false;
export const setDialogHostMounted = (v: boolean) => { hostMounted = v; };

/** Instead of alert(): a non-blocking notification (top right). If no type is given it is inferred from the text (error words → red). */
export const notify = (message: unknown, kind?: ToastKind): void => {
  const text = String(message ?? '');
  window.dispatchEvent(new CustomEvent<ToastDetail>(TOAST_EVENT, { detail: { message: text, kind: kind || (ERR.test(text) ? 'error' : 'info') } }));
};

/** Instead of confirm(): an in-app confirm box; Promise<boolean>. If the box cannot be drawn (no host), the safe side: false. */
export const confirmDialog = (message: string, options?: ConfirmOptions): Promise<boolean> =>
  new Promise<boolean>((resolve) => {
    if (!hostMounted) { resolve(false); return; }
    window.dispatchEvent(new CustomEvent<DialogDetail>(DIALOG_EVENT, { detail: { type: 'confirm', message, options, resolve: (v) => resolve(v === true) } }));
  });

/** Instead of prompt(): in-app text input; Cancel → null. */
export const promptDialog = (message: string, defaultValue = '', options?: ConfirmOptions): Promise<string | null> =>
  new Promise<string | null>((resolve) => {
    if (!hostMounted) { resolve(null); return; }
    window.dispatchEvent(new CustomEvent<DialogDetail>(DIALOG_EVENT, { detail: { type: 'prompt', message, defaultValue, options, resolve: (v) => resolve(typeof v === 'string' ? v : null) } }));
  });
