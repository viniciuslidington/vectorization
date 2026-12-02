"use client";

import { useEffect, useRef } from "react";

type Point = { x: number; y: number };
type Pulse = Point & { started: number };

const spacing = 24;
const hoverRadius = 152;
const pulseDuration = 700;
const pulseRadius = 250;
const pulseBand = 26;

export function InteractiveGrid() {
  const surface = useRef<HTMLCanvasElement>(null);

  useEffect(() => {
    const element = surface.current;
    const parent = element?.parentElement;
    const drawing = element?.getContext("2d");
    if (!element || !parent || !drawing) return;

    const canvas = element;
    const host = parent;
    const context = drawing;

    const reducedMotion = window.matchMedia("(prefers-reduced-motion: reduce)");
    const pointer = { x: 0, y: 0 };
    const glow = { x: 0, y: 0, strength: 0 };
    let inside = false;
    let pulse: Pulse | null = null;
    let frame: number | undefined;
    let previousTime = 0;
    let width = 0;
    let height = 0;
    let points = new Path2D();
    let anchors = new Path2D();

    function paintBase() {
      context.clearRect(0, 0, width, height);
      context.fillStyle = "#373341";
      context.fill(points);
      context.strokeStyle = "#4c465a";
      context.lineWidth = 1;
      context.stroke(anchors);
    }

    function paintLight(origin: Point, strength: number, front?: number) {
      const reach = front === undefined ? hoverRadius : front + pulseBand;
      const firstX = Math.max(spacing / 2, Math.floor((origin.x - reach) / spacing) * spacing + spacing / 2);
      const firstY = Math.max(spacing / 2, Math.floor((origin.y - reach) / spacing) * spacing + spacing / 2);
      context.fillStyle = front === undefined ? "#b6a2ff" : "#81e7ff";

      for (let y = firstY; y < Math.min(height, origin.y + reach); y += spacing) {
        for (let x = firstX; x < Math.min(width, origin.x + reach); x += spacing) {
          const dx = x - origin.x;
          const dy = y - origin.y;
          const distance = Math.hypot(dx, dy);
          const falloff = front === undefined ? 1 - distance / hoverRadius : 1 - Math.abs(distance - front) / pulseBand;
          if (falloff <= 0) continue;

          const intensity = falloff * falloff * strength;
          const displacement = intensity * 10 / Math.max(distance, 1);
          context.globalAlpha = intensity;
          context.beginPath();
          context.arc(x + dx * displacement, y + dy * displacement, 1 + 2.2 * intensity, 0, 2 * Math.PI);
          context.fill();
        }
      }
      context.globalAlpha = 1;
    }

    function draw(time: number) {
      frame = undefined;
      const elapsed = previousTime ? Math.min(time - previousTime, 32) : 16;
      previousTime = time;
      const easing = 1 - Math.exp(-elapsed / 64);
      glow.x += (pointer.x - glow.x) * easing;
      glow.y += (pointer.y - glow.y) * easing;
      glow.strength += (Number(inside) - glow.strength) * easing;
      if (glow.strength < 0.01) glow.strength = 0;
      if (glow.strength > 0.99) glow.strength = 1;

      paintBase();
      if (glow.strength > 0) paintLight(glow, glow.strength);
      if (pulse) {
        const progress = Math.max(0, (time - pulse.started) / pulseDuration);
        if (progress >= 1) pulse = null;
        else paintLight(pulse, 1 - progress, progress * pulseRadius);
      }

      const moving = inside && Math.hypot(glow.x - pointer.x, glow.y - pointer.y) > 0.5;
      if (moving || glow.strength !== Number(inside) || pulse) requestDraw();
      else previousTime = 0;
    }

    function requestDraw() {
      if (frame === undefined) frame = requestAnimationFrame(draw);
    }

    function resize() {
      const bounds = host.getBoundingClientRect();
      width = bounds.width;
      height = bounds.height;
      const scale = Math.min(window.devicePixelRatio, 2);
      canvas.width = Math.round(width * scale);
      canvas.height = Math.round(height * scale);
      context.setTransform(scale, 0, 0, scale, 0, 0);

      points = new Path2D();
      anchors = new Path2D();
      for (let y = spacing / 2, row = 0; y < height; y += spacing, row++) {
        for (let x = spacing / 2, column = 0; x < width; x += spacing, column++) {
          if (row % 6 === 0 && column % 6 === 0) {
            anchors.moveTo(x - 3, y);
            anchors.lineTo(x + 3, y);
            anchors.moveTo(x, y - 3);
            anchors.lineTo(x, y + 3);
          } else {
            points.moveTo(x + 1, y);
            points.arc(x, y, 1, 0, 2 * Math.PI);
          }
        }
      }
      paintBase();
      if (inside || pulse) requestDraw();
    }

    function track(event: PointerEvent) {
      if (event.pointerType !== "mouse" || reducedMotion.matches) return;
      const bounds = host.getBoundingClientRect();
      pointer.x = event.clientX - bounds.left;
      pointer.y = event.clientY - bounds.top;
      if (!inside && glow.strength === 0) {
        glow.x = pointer.x;
        glow.y = pointer.y;
      }
      inside = true;
      requestDraw();
    }

    function leave() {
      inside = false;
      if (glow.strength > 0) requestDraw();
    }

    function emitPulse(event: PointerEvent) {
      if (event.pointerType !== "mouse" || event.button !== 0 || reducedMotion.matches) return;
      track(event);
      pulse = { ...pointer, started: performance.now() };
    }

    function updateMotion() {
      if (!reducedMotion.matches) return;
      if (frame !== undefined) cancelAnimationFrame(frame);
      frame = undefined;
      previousTime = 0;
      inside = false;
      glow.strength = 0;
      pulse = null;
      paintBase();
    }

    const observer = new ResizeObserver(resize);
    observer.observe(host);
    host.addEventListener("pointermove", track, { passive: true });
    host.addEventListener("pointerleave", leave, { passive: true });
    host.addEventListener("pointerdown", emitPulse, { passive: true });
    reducedMotion.addEventListener("change", updateMotion);
    resize();

    return () => {
      observer.disconnect();
      host.removeEventListener("pointermove", track);
      host.removeEventListener("pointerleave", leave);
      host.removeEventListener("pointerdown", emitPulse);
      reducedMotion.removeEventListener("change", updateMotion);
      if (frame !== undefined) cancelAnimationFrame(frame);
    };
  }, []);

  return <canvas ref={surface} className="landing-interactive-grid" aria-hidden="true" />;
}
