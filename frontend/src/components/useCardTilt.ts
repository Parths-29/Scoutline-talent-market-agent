import { useMotionTemplate, useMotionValue, useReducedMotion, useSpring, useTransform } from "framer-motion";
import type { MouseEvent } from "react";

export default function useCardTilt(tiltIntensity = 6) {
  const reducedMotion = useReducedMotion();
  const pointerX = useMotionValue(50);
  const pointerY = useMotionValue(50);
  const rotateX = useSpring(useTransform(pointerY, [0, 100], [tiltIntensity, -tiltIntensity]), { stiffness: 180, damping: 24 });
  const rotateY = useSpring(useTransform(pointerX, [0, 100], [-tiltIntensity, tiltIntensity]), { stiffness: 180, damping: 24 });
  const glareX = useTransform(pointerX, [0, 100], ["15%", "85%"]);
  const glareY = useTransform(pointerY, [0, 100], ["15%", "85%"]);
  const glare = useMotionTemplate`radial-gradient(360px circle at ${glareX} ${glareY}, rgba(172, 219, 255, 0.2), transparent 68%)`;

  function trackPointer(event: MouseEvent<HTMLElement>) {
    if (reducedMotion) return;
    const bounds = event.currentTarget.getBoundingClientRect();
    pointerX.set(((event.clientX - bounds.left) / bounds.width) * 100);
    pointerY.set(((event.clientY - bounds.top) / bounds.height) * 100);
  }

  function resetPointer() {
    pointerX.set(50);
    pointerY.set(50);
  }

  return {
    reducedMotion,
    glare,
    onMouseMove: trackPointer,
    onMouseLeave: resetPointer,
    style: {
      rotateX: reducedMotion ? 0 : rotateX,
      rotateY: reducedMotion ? 0 : rotateY,
      transformPerspective: 900,
    },
  };
}
