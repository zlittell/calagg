import { useEffect, useRef } from "react";

/** Calls onIdle after a while without a touch, click or key. */
export function useIdle(active: boolean, minutes: number, onIdle: () => void) {
  const callback = useRef(onIdle);
  callback.current = onIdle;
  useEffect(() => {
    if (!active) return;
    let timer = 0;
    const restart = () => {
      clearTimeout(timer);
      timer = window.setTimeout(() => callback.current(), minutes * 60_000);
    };
    restart();
    const kinds = ["pointerdown", "keydown", "wheel", "touchmove"];
    kinds.forEach((kind) => window.addEventListener(kind, restart, { passive: true }));
    return () => {
      clearTimeout(timer);
      kinds.forEach((kind) => window.removeEventListener(kind, restart));
    };
  }, [active, minutes]);
}
