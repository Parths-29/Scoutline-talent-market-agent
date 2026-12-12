import { motion, useReducedMotion } from "framer-motion";
import { useMemo, useState } from "react";
import type { SkillStat } from "../types";

interface SkillWheelProps {
  skills: SkillStat[];
  onEvidence: (skill: SkillStat, trigger: HTMLElement | SVGPathElement) => void;
}

function pointAt(angle: number, radius: number) {
  const radians = ((angle - 90) * Math.PI) / 180;
  return [200 + radius * Math.cos(radians), 200 + radius * Math.sin(radians)];
}

function wedgePath(start: number, end: number, innerRadius: number, outerRadius: number) {
  const [x1, y1] = pointAt(start, outerRadius);
  const [x2, y2] = pointAt(end, outerRadius);
  const [x3, y3] = pointAt(end, innerRadius);
  const [x4, y4] = pointAt(start, innerRadius);
  const largeArc = end - start > 180 ? 1 : 0;
  return `M ${x1} ${y1} A ${outerRadius} ${outerRadius} 0 ${largeArc} 1 ${x2} ${y2} L ${x3} ${y3} A ${innerRadius} ${innerRadius} 0 ${largeArc} 0 ${x4} ${y4} Z`;
}

function formatShare(value: number) {
  return `${new Intl.NumberFormat(undefined, { maximumFractionDigits: 1 }).format(value)}%`;
}

export default function SkillWheel({ skills, onEvidence }: SkillWheelProps) {
  const reducedMotion = useReducedMotion();
  const [activeIndex, setActiveIndex] = useState(0);
  const wheelSkills = useMemo(() => skills.slice(0, 8), [skills]);
  const rankedSkills = useMemo(() => skills.slice(8, 15), [skills]);
  const topShare = wheelSkills[0]?.share_pct ?? 0;
  const anglePerSkill = 360 / Math.max(wheelSkills.length, 1);
  const active = wheelSkills[activeIndex];
  const wedges = useMemo(() => wheelSkills.map((skill, index) => {
    const ratio = topShare > 0 ? Math.max(0.18, skill.share_pct / topShare) : 0.18;
    const outer = 72 + (180 - 72) * ratio;
    const gap = 1.8;
    return {
      skill,
      index,
      path: wedgePath(index * anglePerSkill + gap, (index + 1) * anglePerSkill - gap, 72, outer),
    };
  }), [anglePerSkill, topShare, wheelSkills]);

  return (
    <div className="skills-layout">
      <div className="wheel-wrap">
        <svg className="skill-wheel" viewBox="0 0 400 400" role="group" aria-label="Top eight skills by posting share">
          <defs>
            <radialGradient id="wheelGlow">
              <stop offset="0%" stopColor="#92dcff" />
              <stop offset="100%" stopColor="#527ff2" />
            </radialGradient>
          </defs>
          <circle cx="200" cy="200" r="181" fill="none" stroke="rgba(176,207,237,.18)" />
          {wedges.map(({ skill, index, path }) => (
            <motion.path
              key={skill.skill}
              d={path}
              fill={index % 2 === 0 ? "url(#wheelGlow)" : "#a8dbec"}
              stroke="var(--navy)"
              strokeWidth="2"
              role="button"
              tabIndex={0}
              aria-label={`${skill.skill}, mentioned in ${skill.count} postings, ${formatShare(skill.share_pct)} share`}
              aria-pressed={activeIndex === index}
              className={`wheel-wedge ${activeIndex === index ? "is-active" : ""}`}
              animate={{ opacity: activeIndex === index ? 1 : 0.56, scale: activeIndex === index ? 1.025 : 1 }}
              transition={reducedMotion ? { duration: 0 } : { type: "spring", stiffness: 260, damping: 24 }}
              onMouseEnter={() => setActiveIndex(index)}
              onFocus={() => setActiveIndex(index)}
              onClick={(event) => {
                setActiveIndex(index);
                onEvidence(skill, event.currentTarget);
              }}
              onKeyDown={(event) => {
                if (event.key === "Enter" || event.key === " ") {
                  event.preventDefault();
                  setActiveIndex(index);
                  onEvidence(skill, event.currentTarget);
                }
              }}
            />
          ))}
          <circle cx="200" cy="200" r="66" fill="var(--navy)" stroke="rgba(198,224,255,.26)" />
          <text x="200" y="188" textAnchor="middle" className="wheel-centre-name">{active?.skill ?? "Skills"}</text>
          <text x="200" y="218" textAnchor="middle" className="wheel-centre-share">{formatShare(active?.share_pct ?? 0)}</text>
        </svg>
        <div className="wheel-legend" aria-hidden="true">Top 8 skills · select a segment for evidence</div>
        <ol className="wheel-key" aria-label="Top eight skill counts">
          {wheelSkills.map((skill, index) => (
            <li key={skill.skill}>
              <button
                type="button"
                aria-label={`View evidence for ${skill.skill}, ${skill.count} postings`}
                onMouseEnter={() => setActiveIndex(index)}
                onFocus={() => setActiveIndex(index)}
                onClick={(event) => {
                  setActiveIndex(index);
                  onEvidence(skill, event.currentTarget);
                }}
              >
                <i className={`wheel-key-dot wheel-key-${index % 2}`} />
                <span>{skill.skill}</span>
                <b className="mono">{skill.count}</b>
              </button>
            </li>
          ))}
        </ol>
      </div>
      <ol className="skills-ranked" start={9} aria-label="Skills ranked 9 through 15">
        {rankedSkills.map((skill, index) => (
          <li key={skill.skill}>
            <span className="rank-number">{index + 9}</span>
            <div className="rank-content">
              <div className="rank-label">
                <span>{skill.skill}</span>
                <span className="mono">{skill.count}</span>
              </div>
              <div className="thin-bar"><span style={{ width: `${topShare ? (skill.share_pct / topShare) * 100 : 0}%` }} /></div>
            </div>
            <span className="rank-share">{formatShare(skill.share_pct)}</span>
          </li>
        ))}
      </ol>
      <table className="sr-only">
        <caption>All skill counts and posting shares</caption>
        <thead><tr><th>Rank</th><th>Skill</th><th>Postings</th><th>Share</th></tr></thead>
        <tbody>
          {skills.map((skill, index) => (
            <tr key={skill.skill}><td>{index + 1}</td><td>{skill.skill}</td><td>{skill.count}</td><td>{formatShare(skill.share_pct)}</td></tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
