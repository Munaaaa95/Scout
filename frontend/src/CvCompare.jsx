import { useScout } from "./context.js";
import { FactId } from "./ui.jsx";

// Each line of a tailored CV beside your own wording that it came from.
export default function CvCompare({ doc: { cv, report } }) {
  const mine = useScout().profile.profile;
  const rows = [["Headline", cv.headline, mine.headline], ["Summary", cv.summary, mine.summary]].filter(([, now]) => now);
  if (!report.trace?.length) return <p className="muted">This CV was made before Scout kept line-by-line sources. Tailor it again to compare.</p>;
  let section = "";
  return (
    <div className="compare" role="table" aria-label="Tailored CV beside your own wording">
      <div className="compare-row head" role="row"><span role="columnheader">On this CV</span><span role="columnheader">In your details</span></div>
      {rows.map(([label, now, was]) => (
        <div className="compare-row" role="row" key={label}>
          <div role="cell"><span className="hint">{label}</span><p>{now}</p></div>
          <div role="cell"><span className="hint">{label}</span><p>{was || <span className="muted">None. Written from your CV and fact-checked.</span>}</p></div>
        </div>
      ))}
      {report.trace.map((t, i) => {
        const heading = t.section !== section && t.section;
        section = t.section;
        return (
          <div key={i} role="rowgroup">
            {heading && <h3 role="row"><span role="cell">{heading}</span></h3>}
            <div className="compare-row" role="row">
              <div role="cell"><p>{t.text}</p></div>
              <div role="cell">{t.sources.map((s, n) => <p key={n}><FactId>{t.source_ids[n]}</FactId> {s.replace(/\.$/, "") === t.text ? <span className="muted">Same wording</span> : s}</p>)}</div>
            </div>
          </div>
        );
      })}
    </div>
  );
}
