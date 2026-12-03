import { useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from "react";

import { ToastContext, type ToastKind } from "./context";

const LIFETIME_MS = 4500;
// An open popup is in the browser's top layer, above everything else; a popover can join it there.
const TOP_LAYER = "showPopover" in HTMLElement.prototype;

interface Item {
  id: number;
  kind: ToastKind;
  text: string;
}

export function ToastProvider({ children }: { children: ReactNode }) {
  const [items, setItems] = useState<Item[]>([]);
  const next = useRef(0);

  const show = useCallback((kind: ToastKind, text: string) => {
    const id = next.current++;
    setItems((prev) => [...prev, { id, kind, text }]);
    setTimeout(() => {
      setItems((prev) => prev.filter((t) => t.id !== id));
    }, LIFETIME_MS);
  }, []);

  const box = useRef<HTMLDivElement>(null);
  const raised = useRef(-1);
  useEffect(() => {
    const el = box.current;
    if (!el || !TOP_LAYER) return;
    const newest = items.at(-1)?.id;
    if (newest !== undefined && newest <= raised.current) return; // only an older one went away
    if (el.matches(":popover-open")) el.hidePopover();
    if (newest === undefined) return;
    el.showPopover(); // last in is on top, so this covers a popup opened since the previous message
    raised.current = newest;
  }, [items]);

  const api = useMemo(() => ({ show }), [show]);
  return (
    <ToastContext value={api}>
      {children}
      <div ref={box} className="toasts" aria-live="polite" popover={TOP_LAYER ? "manual" : undefined}>
        {items.map((t) => (
          <div key={t.id} className={`toast ${t.kind}`} role={t.kind === "error" ? "alert" : "status"}>
            {t.text}
          </div>
        ))}
      </div>
    </ToastContext>
  );
}
