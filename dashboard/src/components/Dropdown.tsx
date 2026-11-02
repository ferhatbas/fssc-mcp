import React, { useEffect, useLayoutEffect, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import { Check, ChevronDown } from 'lucide-react';

interface DropdownProps {
  /** Trigger content (icon + short name) */
  label: React.ReactNode;
  title?: string;
  /** Small badge to the right of the trigger (count/status) */
  badge?: React.ReactNode;
  /** Highlight: active filter, selected item... */
  active?: boolean;
  align?: 'left' | 'right';
  /** Panel width (Tailwind class) */
  panelClass?: string;
  disabled?: boolean;
  children: (close: () => void) => React.ReactNode;
}

/**
 * Trigger + dropdown panel. The panel is rendered into the body (portal) as `position: fixed`: it is not caught by cards' `overflow-hidden` clipping
 * or by ancestors carrying `backdrop-filter`/`transform` (which break fixed positioning); outside click, Esc, resize and scroll are handled.
 */
export const Dropdown: React.FC<DropdownProps> = ({ label, title, badge, active, align = 'left', panelClass = 'w-64', disabled, children }) => {
  const [open, setOpen] = useState(false);
  const [pos, setPos] = useState<{ top: number; left?: number; right?: number }>({ top: 0 });
  const btnRef = useRef<HTMLButtonElement>(null);
  const panelRef = useRef<HTMLDivElement>(null);

  const place = () => {
    const r = btnRef.current?.getBoundingClientRect();
    if (!r) return;
    setPos(align === 'right'
      ? { top: r.bottom + 4, right: Math.max(8, window.innerWidth - r.right) }
      : { top: r.bottom + 4, left: Math.max(8, r.left) });
  };

  useLayoutEffect(() => {
    if (open) place();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open]);

  useEffect(() => {
    if (!open) return;
    const onDown = (e: MouseEvent) => {
      const t = e.target as Node;
      if (btnRef.current?.contains(t) || panelRef.current?.contains(t)) return;
      setOpen(false);
    };
    const onKey = (e: KeyboardEvent) => { if (e.key === 'Escape') setOpen(false); };
    const onMove = () => place();
    document.addEventListener('mousedown', onDown);
    document.addEventListener('keydown', onKey);
    window.addEventListener('resize', onMove);
    window.addEventListener('scroll', onMove, true);
    return () => {
      document.removeEventListener('mousedown', onDown);
      document.removeEventListener('keydown', onKey);
      window.removeEventListener('resize', onMove);
      window.removeEventListener('scroll', onMove, true);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open]);

  return (
    <>
      <button
        ref={btnRef}
        type="button"
        disabled={disabled}
        onClick={() => setOpen(o => !o)}
        aria-haspopup="menu"
        aria-expanded={open}
        title={title}
        className={`px-2.5 py-1.5 rounded-lg border text-xs font-semibold whitespace-nowrap transition flex items-center gap-1.5 disabled:opacity-50 ${
          active ? 'bg-acd text-ac border-ac/60' : 'bg-sunk text-ink2 border-line hover:border-line2 hover:text-ink'
        }`}
      >
        {label}
        {badge}
        <ChevronDown className={`w-3 h-3 transition-transform ${open ? 'rotate-180' : ''}`} />
      </button>
      {open && createPortal(
        <div
          ref={panelRef}
          role="menu"
          style={{ position: 'fixed', top: pos.top, left: pos.left, right: pos.right }}
          className={`z-50 ${panelClass} max-w-[92vw] bg-panel border border-line rounded-xl shadow-xl p-1.5 text-ink`}
        >
          {children(() => setOpen(false))}
        </div>,
        document.body
      )}
    </>
  );
};

interface DropdownItemProps {
  icon?: React.ReactNode;
  label: React.ReactNode;
  hint?: string;
  active?: boolean;
  disabled?: boolean;
  danger?: boolean;
  onClick: () => void;
}

/** Single option in the dropdown panel: the selected one is marked. */
export const DropdownItem: React.FC<DropdownItemProps> = ({ icon, label, hint, active, disabled, danger, onClick }) => (
  <button
    type="button"
    role="menuitem"
    disabled={disabled}
    title={hint}
    onClick={onClick}
    className={`w-full flex items-center gap-2 px-2.5 py-1.5 rounded-lg text-[11px] text-left transition disabled:opacity-50 ${
      danger ? 'text-err hover:bg-errd/40' : active ? 'bg-acd text-ac' : 'text-ink hover:bg-sunk'
    }`}
  >
    {icon}
    <span className="flex-1 min-w-0">
      <span className="block truncate">{label}</span>
      {hint && <span className="block text-[10px] text-ink3 truncate">{hint}</span>}
    </span>
    {active && <Check className="w-3.5 h-3.5 shrink-0" />}
  </button>
);
