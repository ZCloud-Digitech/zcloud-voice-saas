/**
 * Turns an uploaded file into plain text. Supported: PDF, DOCX, TXT/Markdown, FAQ (text).
 * The file type is checked against its magic bytes, not just the extension.
 */
export const MAX_UPLOAD_BYTES = 10 * 1024 * 1024;

export type KnowledgeFileType = 'PDF' | 'DOCX' | 'TXT' | 'MARKDOWN' | 'FAQ';

export class UnsupportedDocumentError extends Error {
  code = 'UNSUPPORTED_DOCUMENT';
}

export function detectFileType(filename: string, bytes: Uint8Array, declared?: string | null): KnowledgeFileType {
  const name = (filename || '').toLowerCase();
  const isPdfMagic = bytes.length > 4 && bytes[0] === 0x25 && bytes[1] === 0x50 && bytes[2] === 0x44 && bytes[3] === 0x46; // %PDF
  const isZipMagic = bytes.length > 4 && bytes[0] === 0x50 && bytes[1] === 0x4b && bytes[2] === 0x03 && bytes[3] === 0x04; // PK..

  if (name.endsWith('.pdf') || declared === 'PDF') {
    if (!isPdfMagic) throw new UnsupportedDocumentError('File is named PDF but is not a PDF.');
    return 'PDF';
  }
  if (name.endsWith('.docx') || declared === 'DOCX') {
    if (!isZipMagic) throw new UnsupportedDocumentError('File is named DOCX but is not a DOCX (zip) file.');
    return 'DOCX';
  }
  if (isPdfMagic || isZipMagic) {
    throw new UnsupportedDocumentError('Binary file with an unexpected extension; upload PDF, DOCX, TXT or FAQ.');
  }
  if (declared === 'FAQ' || name.includes('faq')) return 'FAQ';
  if (name.endsWith('.md') || declared === 'MARKDOWN') return 'MARKDOWN';
  if (name.endsWith('.txt') || !name.includes('.') || declared === 'TXT') return 'TXT';
  throw new UnsupportedDocumentError(`Unsupported file type: ${filename}. Upload PDF, DOCX, TXT or FAQ.`);
}

export async function extractText(type: KnowledgeFileType, bytes: Uint8Array): Promise<string> {
  if (bytes.byteLength > MAX_UPLOAD_BYTES) {
    throw new UnsupportedDocumentError(`File is larger than ${MAX_UPLOAD_BYTES / (1024 * 1024)} MB.`);
  }
  let text: string;
  if (type === 'PDF') {
    const { extractText: pdfText, getDocumentProxy } = await import('unpdf');
    const pdf = await getDocumentProxy(new Uint8Array(bytes));
    const result = await pdfText(pdf, { mergePages: false });
    text = (Array.isArray(result.text) ? result.text : [result.text]).join('\n\n');
  } else if (type === 'DOCX') {
    const mammoth = await import('mammoth');
    const result = await mammoth.extractRawText({ buffer: Buffer.from(bytes) });
    text = result.value;
  } else {
    text = new TextDecoder('utf-8', { fatal: false }).decode(bytes);
  }
  // Normalise whitespace and strip control characters (keeps Tamil and other scripts intact).
  text = text
    .replace(/\r\n?/g, '\n')
    .replace(/[\u0000-\u0008\u000B\u000C\u000E-\u001F\u007F]/g, '')
    .replace(/[ \t]+/g, ' ')
    .replace(/\n{3,}/g, '\n\n')
    .trim();
  if (!text) throw new UnsupportedDocumentError('No readable text found in the document (scanned PDFs need OCR).');
  return text;
}
