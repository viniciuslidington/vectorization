import { useCallback, useEffect, useRef } from "react";
import type { MouseEvent } from "react";

const duration = 950;
const scrollKeys = new Set(["ArrowUp", "ArrowDown", "PageUp", "PageDown", "Home", "End", " "]);

export function useSectionScroll() {
  const frame = useRef<number | null>(null);

  const cancel = useCallback(() => {
    if (frame.current !== null) cancelAnimationFrame(frame.current);
    frame.current = null;
  }, []);

  useEffect(() => {
    function cancelOnScrollKey(event: KeyboardEvent) {
      if (scrollKeys.has(event.key)) cancel();
    }

    window.addEventListener("wheel", cancel, { passive: true });
    window.addEventListener("touchstart", cancel, { passive: true });
    window.addEventListener("popstate", cancel);
    window.addEventListener("keydown", cancelOnScrollKey);
    return () => {
      cancel();
      window.removeEventListener("wheel", cancel);
      window.removeEventListener("touchstart", cancel);
      window.removeEventListener("popstate", cancel);
      window.removeEventListener("keydown", cancelOnScrollKey);
    };
  }, [cancel]);

  return function followSection(event: MouseEvent<HTMLDivElement>) {
    if (event.defaultPrevented || event.button !== 0 || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
    const anchor = event.target instanceof Element
      ? event.target.closest<HTMLAnchorElement>('a[href^="#"]:not(.skip-link)')
      : null;
    const hash = anchor?.hash;
    if (!hash || !event.currentTarget.contains(anchor)) return;

    cancel();
    const destination = document.getElementById(hash.slice(1));
    const viewport = document.scrollingElement;
    const reducedMotion = window.matchMedia("(prefers-reduced-motion: reduce)");
    if (!destination || !viewport || reducedMotion.matches) return;

    event.preventDefault();
    const start = window.scrollY;
    const margin = parseFloat(getComputedStyle(destination).scrollMarginTop);
    const top = start + destination.getBoundingClientRect().top - margin;
    const end = Math.max(0, Math.min(top, viewport.scrollHeight - viewport.clientHeight));
    if (hash !== window.location.hash) window.history.pushState(null, "", hash);

    const started = performance.now();
    const scroll = (now: number) => {
      const progress = reducedMotion.matches ? 1 : Math.max(0, Math.min(1, (now - started) / duration));
      const eased = progress * progress * (3 - 2 * progress);
      window.scrollTo(0, start + (end - start) * eased);
      if (progress < 1) {
        frame.current = requestAnimationFrame(scroll);
      } else {
        frame.current = null;
        destination.focus({ preventScroll: true });
      }
    };

    if (Math.abs(end - start) < 1) scroll(started + duration);
    else frame.current = requestAnimationFrame(scroll);
  };
}
