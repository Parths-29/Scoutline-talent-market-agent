import { motion } from "framer-motion";
import type { ReactNode } from "react";
import useCardTilt from "./useCardTilt";

interface GlareCardProps {
  label: string;
  value: ReactNode;
  detail: string;
  confidence?: "High" | "Medium" | "Low";
  children?: ReactNode;
  tiltIntensity?: number;
}

export default function GlareCard({ label, value, detail, confidence, children, tiltIntensity = 6 }: GlareCardProps) {
  const tilt = useCardTilt(tiltIntensity);

  return (
    <motion.article
      className="glare-card"
      onMouseMove={tilt.onMouseMove}
      onMouseLeave={tilt.onMouseLeave}
      style={{
        ...tilt.style,
        backgroundImage: tilt.reducedMotion ? undefined : tilt.glare,
      }}
    >
      <div className="glare-card-heading">
        <span>{label}</span>
        {confidence && <span className={`confidence-dot confidence-${confidence.toLowerCase()}`}>{confidence}</span>}
      </div>
      <strong className="glare-card-value">{value}</strong>
      <span className="glare-card-detail">{detail}</span>
      {children}
    </motion.article>
  );
}
