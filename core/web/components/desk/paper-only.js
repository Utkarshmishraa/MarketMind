// Owner 19 Nov 2026 (21:00): the rules that lost on the record run on paper only: no alert, no Take now row. Ideas shows
// them in their own group, each row with its measured record, the group head saying what promotion takes. Every word is
// served (core/ideas/desk_view.py standing_rows, core/ideas/family_standing.py); this file only groups and reads them. Pure.

/** The group, after the three bands, drawn only while it has a row. */
export const PAPER_BAND = Object.freeze({id: 'paper', title: 'Paper only', open: true});

/** The served paper only record of a row ({label, record, promote, gate}), else null. */
export const paperStanding = row => (row && row.paper_standing && typeof row.paper_standing === 'object' && row.paper_standing.record
  ? row.paper_standing : null);

/** The group head's two plain lines from the first row that carries them: what it means and what promotion takes. */
export function paperHead(band) {
  const first = (band?.rows || []).map(paperStanding).find(Boolean);
  return first ? {means: `${first.label}. These rules keep running and are measured on paper; they send no alert and no Take now row.`,
    promote: first.promote} : null;
}

/** The sections with the Paper only group after them (when a row is in it); a row of that group leaves its own band. */
export function withPaperGroup(sections, rows) {
  const paper = rows.filter(r => paperStanding(r));
  return paper.length ? [...sections.map(s => ({...s, rows: s.rows.filter(r => !paperStanding(r))})), {...PAPER_BAND, rows: paper}]
    : sections;
}

/** Every string the group draws from one row (the screen-words test). */
export const paperStrings = row => {
  const p = paperStanding(row);
  return p ? [PAPER_BAND.title, p.label, p.record, p.promote, p.gate] : [];
};
