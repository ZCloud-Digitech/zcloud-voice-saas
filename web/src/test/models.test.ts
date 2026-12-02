import './helpers/system-context';
import fs from 'fs';
import path from 'path';
import {
  COMPLEX_LLM_MODEL,
  DEFAULT_VOICE_ID,
  DEFAULT_VOICE_LANGUAGE,
  DEFAULT_VOICE_PROVIDER,
  PRIMARY_LLM_MODEL,
  normalizeAiModel,
} from '../lib/models';

function assert(cond: unknown, msg: string) {
  if (!cond) {
    console.error(`❌ FAILED: ${msg}`);
    process.exit(1);
  }
  console.log(`✅ PASSED: ${msg}`);
}

assert(PRIMARY_LLM_MODEL === 'gemini-3.5-flash-lite', 'primary LLM is Gemini 3.5 Flash-Lite');
assert(COMPLEX_LLM_MODEL === 'gemini-3.8-flash', 'complex/tool-turn LLM is Gemini 3.8 Flash');
assert(DEFAULT_VOICE_PROVIDER === 'sarvam' && DEFAULT_VOICE_ID === 'shreya' && DEFAULT_VOICE_LANGUAGE === 'en-IN', 'default voice is Sarvam Bulbul (shreya, en-IN)');
for (const legacy of ['gemini-2.5-flash', 'gemini-2.5-pro', 'gemini-1.5-flash', '', null, undefined]) {
  assert(normalizeAiModel(legacy as any) === PRIMARY_LLM_MODEL, `legacy/empty model "${legacy}" maps to the primary model`);
}
assert(normalizeAiModel('gemini-3.8-flash') === 'gemini-3.8-flash', 'current models are kept');

// No hard-coded retired model ids anywhere in the web source (tests and the model list itself excluded).
const root = path.resolve(__dirname, '..');
const offenders: string[] = [];
function walk(dir: string) {
  for (const entry of fs.readdirSync(dir, { withFileTypes: true })) {
    const full = path.join(dir, entry.name);
    if (entry.isDirectory()) {
      if (entry.name === 'test') continue;
      walk(full);
    } else if (/\.(ts|tsx)$/.test(entry.name) && entry.name !== 'models.ts') {
      if (fs.readFileSync(full, 'utf8').includes('gemini-2.5-flash')) offenders.push(path.relative(root, full));
    }
  }
}
walk(root);
assert(offenders.length === 0, `no hard-coded gemini-2.5-flash in web source ${offenders.join(', ')}`);
console.log('🤖 All model default tests PASSED!');
