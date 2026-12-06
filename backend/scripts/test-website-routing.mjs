import assert from 'node:assert/strict';
import fs from 'node:fs';
import vm from 'node:vm';

const source = fs.readFileSync(new URL('../../dist/settings-page.js', import.meta.url), 'utf8');
const start = source.indexOf('async function openAboutWebsite()');
const end = source.indexOf('\nfunction renderAboutSettings()', start);
assert.ok(start >= 0 && end > start, 'website handler exists');
assert.match(source, /action==='about-website'\)\{openAboutWebsite\(\)/);
const handler = source.slice(start, end);
const youtube = 'https://www.youtube.com/watch?v=dQw4w9WgXcQ';
const bilibili = 'https://b23.tv/F1ty7bh';

async function exercise(fetchImpl, blocked = false) {
  let opened, assigned, lookup;
  const popup = {opener: {}, closed: false, location: {replace(url) { opened = url; }}};
  const window = {open() { return blocked ? null : popup; }, location: {assign(url) { assigned = url; }}};
  const fetch = (...args) => { lookup = args; return fetchImpl(...args); };
  const context = {window, fetch, AbortController, setTimeout, clearTimeout};
  vm.createContext(context);
  await vm.runInContext(handler + '\nopenAboutWebsite()', context);
  assert.equal(lookup[0], 'https://ipwho.is/');
  assert.equal(lookup[1].credentials, 'omit');
  if (!blocked) assert.equal(popup.opener, null);
  return opened ?? assigned;
}
const result = code => async () => ({ok: true, json: async () => ({success: true, country_code: code})});
assert.equal(await exercise(result('CN')), bilibili);
assert.equal(await exercise(result('US')), youtube);
assert.equal(await exercise(async () => { throw Error('offline'); }), youtube);
assert.equal(await exercise(result('CN'), true), bilibili);
assert.equal(await exercise(async () => ({ok: false})), youtube);
console.log('website routing contracts: PASS');
