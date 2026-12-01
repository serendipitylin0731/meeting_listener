// Regression for citation formats observed in actual model responses.
const fs = require('node:fs');
const vm = require('node:vm');
const assert = require('node:assert/strict');
const source = fs.readFileSync('static/app.js', 'utf8');
const start = source.indexOf('function renderSummary(');
const end = source.indexOf('async function showEvidence(', start);
const context = { esc: (value) => String(value ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c])) };
vm.createContext(context);
vm.runInContext(source.slice(start, end), context);
const segment = { id: 'abcd1234' + '0'.repeat(24), start_ms: 31420 };
for (const citation of ['[abcd1234 31秒]', '[abcd1234 31秒31秒]', '[abcd1234 99秒]', '[abcd1234 31秒 讨论录音]']) {
  const html = context.renderSummary(citation, [segment]);
  assert.ok(html.includes("showEvidence('abcd1234')"));
  assert.ok(html.includes('[abcd1234 00:31]'));
}
assert.ok(!context.renderSummary('[deadbeef 0秒]', [segment]).includes('<a '));
assert.ok(!context.renderSummary('[abcd1234 0秒]', [segment, {...segment, id:'abcd1234'+'1'.repeat(24)}]).includes('<a '));
assert.ok(!context.renderSummary('<script>alert(1)</script>', []).includes('<script>'));
console.log('Summary renderer: verified citations resolve to original audio; unknown and ambiguous citations remain text.');

const named = context.renderSummary('[abcd1234 31秒]', [{...segment, recording_title:'周会 <A>'}]);
assert.ok(named.includes('[周会 &lt;A&gt; 00:31]'));
