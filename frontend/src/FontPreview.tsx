import { ArrowUpRight } from "lucide-react";
import { useState } from "react";

type Pairing = "pairing-a" | "pairing-b" | "pairing-c";
type PreviewWidth = "desktop" | "mobile";

const pairings: { id: Pairing; name: string; display: string; interface: string; mono: string; weight: string; notes: string }[] = [
  { id: "pairing-a", name: "A · Warm editorial", display: "Fraunces", interface: "Inter", mono: "JetBrains Mono", weight: "500–560", notes: "Variable display · optical size · soft 40 · true italic" },
  { id: "pairing-b", name: "B · Modern, confident", display: "Bricolage Grotesque", interface: "Geist", mono: "Geist Mono", weight: "600–650", notes: "Variable display · firm forms · no italic accent" },
  { id: "pairing-c", name: "C · Classic contrast", display: "DM Serif Display", interface: "DM Sans", mono: "JetBrains Mono", weight: "400", notes: "Regular display · true italic accent" },
];

function FontSample({ pairing }: { pairing: Pairing }) {
  const italic = pairing !== "pairing-b";
  return (
    <article className={`font-sample ${pairing}`} aria-label={`${pairing} font specimen`}>
      <div className="font-sample-top"><span className="font-eyebrow">A MARKET BUILT ON EVIDENCE</span><span className="font-sample-num">SCOUTLINE · 01</span></div>
      <h2>A hiring market scout that shows its <span className={`font-receipts ${italic ? "is-italic" : ""}`}>receipts<svg viewBox="0 0 180 12" aria-hidden="true"><path d="M4 8 C48 3, 118 12, 176 5" /></svg></span>.</h2>
      <p className="font-sample-copy">Tell us who you’re hiring and where. Scoutline reads real job postings and shows the evidence behind every number.</p>
      <button className="font-sample-button" type="button">Scout this market <ArrowUpRight size={16} /></button>
      <div className="font-sample-stat"><div><span className="font-sample-label">MEDIAN PAY</span><strong>9.8 LPA</strong></div><span className="font-sample-badge">Medium confidence</span></div>
      <h3>You stay with the search, not outside it.</h3>
      <div className="font-sample-card">
        <span className="font-sample-label">MARKET INSIGHT · 37 POSTINGS</span>
        <h4>Pay is strongest for experienced analysts.</h4>
        <p>Annual disclosed salaries cluster around the middle of the observed range.</p>
        <span className="font-sample-badge">Medium</span>
      </div>
      <span className="font-sample-mono">EVIDENCE LEDGER / POSTINGS ANALYSED</span>
    </article>
  );
}

export default function FontPreview({ onClose }: { onClose: () => void }) {
  const [width, setWidth] = useState<PreviewWidth>("desktop");
  return (
    <main className="font-preview-page">
      <div className="landing-container">
        <header className="font-preview-heading">
          <div><p className="eyebrow">Typography preview</p><h1>Choose the voice of Scoutline.</h1><p>Same copy and hierarchy, three self-hosted font pairings. Preview each at desktop and mobile widths.</p></div>
        </header>
        <div className="font-preview-controls" role="group" aria-label="Sample viewport width">
          <span>Specimen width</span>
          <button type="button" aria-pressed={width === "desktop"} onClick={() => setWidth("desktop")}>Desktop · 1440</button>
          <button type="button" aria-pressed={width === "mobile"} onClick={() => setWidth("mobile")}>Mobile · 390</button>
        </div>
        <div className={`font-preview-list ${width}`}>
          {pairings.map((pairing, index) => (
            <section className={`font-pair ${pairing.id}`} key={pairing.id} aria-labelledby={`${pairing.id}-title`}>
              <header className="font-pair-label"><div><span className="font-pair-index">0{index + 1}</span><div><h2 id={`${pairing.id}-title`}>{pairing.name}</h2><p>{pairing.notes}</p></div></div><div className="font-pair-meta"><span>Display <b>{pairing.display}</b> · {pairing.weight}</span><span>UI <b>{pairing.interface}</b> · Mono <b>{pairing.mono}</b></span></div></header>
              <FontSample pairing={pairing.id} />
            </section>
          ))}
        </div>
        <footer className="font-preview-footer"><p>Pairing A is the working default. No font files are loaded from third-party hosts.</p><button type="button" onClick={onClose}>Return to Scoutline <ArrowUpRight size={15} /></button></footer>
      </div>
    </main>
  );
}
