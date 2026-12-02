/**
 * Semantic chunking: split on headings / FAQ questions / paragraphs first, then pack
 * those units into ~maxChars chunks with a small sentence overlap. Units are never cut
 * mid-sentence unless a single sentence is longer than maxChars.
 */
export interface ChunkOptions {
  maxChars?: number;
  overlapChars?: number;
}

const HEADING_RE = /^(#{1,6}\s+.+|[A-Z0-9][A-Z0-9 &/,'()-]{3,60}:?|Q[:.)]\s*.+|\d+(\.\d+)*[.)]\s+.{2,80})$/;

function splitSentences(text: string): string[] {
  const parts = text.match(/[^.!?।\n]+[.!?।]+["')\]]*\s*|[^.!?।\n]+$/g);
  return (parts || [text]).map((s) => s.trim()).filter(Boolean);
}

function semanticUnits(text: string): string[] {
  const units: string[] = [];
  let current: string[] = [];
  const flush = () => {
    const joined = current.join('\n').trim();
    if (joined) units.push(joined);
    current = [];
  };
  for (const rawLine of text.split('\n')) {
    const line = rawLine.trim();
    if (!line) {
      flush();
      continue;
    }
    // A heading or FAQ question starts a new unit and stays attached to what follows it.
    if (HEADING_RE.test(line) && current.length > 0) flush();
    current.push(line);
  }
  flush();
  return units;
}

export function chunkText(text: string, options: ChunkOptions = {}): string[] {
  const maxChars = options.maxChars ?? 800;
  const overlapChars = options.overlapChars ?? 120;
  const chunks: string[] = [];
  let buffer = '';

  const pushBuffer = () => {
    const trimmed = buffer.trim();
    if (trimmed) chunks.push(trimmed);
    // Carry the tail sentences over for context continuity.
    const tail = splitSentences(trimmed);
    let overlap = '';
    for (let i = tail.length - 1; i >= 0 && overlap.length + tail[i].length <= overlapChars; i--) {
      overlap = `${tail[i]} ${overlap}`;
    }
    buffer = overlap.trim();
  };

  for (const unit of semanticUnits(text)) {
    if (unit.length > maxChars) {
      for (const sentence of splitSentences(unit)) {
        const pieces = sentence.length > maxChars ? sentence.match(new RegExp(`.{1,${maxChars}}`, 'gs')) || [] : [sentence];
        for (const piece of pieces) {
          if (buffer && buffer.length + piece.length + 1 > maxChars) pushBuffer();
          buffer = buffer ? `${buffer} ${piece}` : piece;
        }
      }
      continue;
    }
    if (buffer && buffer.length + unit.length + 2 > maxChars) pushBuffer();
    buffer = buffer ? `${buffer}\n\n${unit}` : unit;
  }
  if (buffer.trim() && (chunks.length === 0 || !chunks[chunks.length - 1].endsWith(buffer.trim()))) {
    chunks.push(buffer.trim());
  }
  return chunks;
}
