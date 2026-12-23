// Desktop UX contracts (no browser / network / Tauri build required):
// 1. Full-window file drop overlay: static markup + stylesheet + theme-aware CSS,
//    default hidden and only shown while html[data-file-drop] is set.
// 2. Drag/drop behavior in the real dist/app.js (loaded in the project's Node VM
//    harness): files anywhere show the overlay, drop dispatches `budian-files`,
//    focuses #prompt and clears the overlay; effort reorder still works and never
//    raises the file overlay.
// 3. "Add workspace" in the desktop app: chooseWorkspaceFolder() calls the Tauri
//    `pick_folder` command (both bridge shapes), cancels silently, applies the
//    picked OS path (normalised, POST /api/workspaces), and falls back to the
//    manual dialog in browsers or when the command fails. The manual dialog only
//    prefills an absolute homeWorkspace.
import assert from 'node:assert/strict';
import fs from 'node:fs';
import {createRequire} from 'node:module';
import {fileURLToPath} from 'node:url';

const root = new URL('../../', import.meta.url);
const read = (rel) => fs.readFileSync(fileURLToPath(new URL(rel, root)), 'utf8');
const exists = (rel) => fs.existsSync(fileURLToPath(new URL(rel, root)));
const require = createRequire(import.meta.url);
const {createHarness} = require(fileURLToPath(new URL('../tests/fixtures/phase3_harness.js', import.meta.url)));

const tests = [];
function test(name, fn) {
  tests.push({name, fn});
}

function ruleBody(css, selector) {
  // Match the selector followed by "{" so ".file-drop-tile" never matches
  // ".file-drop-tiles { ... }".
  const pattern = selector
    .split(/\s+/)
    .map((part) => part.replace(/[.*+?^${}()|[\]\\]/g, '\\$&'))
    .join('\\s+');
  const match = new RegExp(pattern + '\\s*\\{').exec(css);
  assert.ok(match, `CSS selector missing: ${selector}`);
  const open = css.indexOf('{', match.index);
  const close = css.indexOf('}', open);
  assert.ok(open !== -1 && close !== -1, `unterminated CSS rule: ${selector}`);
  return css.slice(open + 1, close).replace(/\s+/g, ' ');
}

// ---------------------------------------------------------------------------
// Static contracts: markup + stylesheet
// ---------------------------------------------------------------------------

test('index.html ships the overlay markup, 3 icon tiles, copy and the stylesheet link', () => {
  const html = read('dist/index.html');
  assert.match(html, /<div class="file-drop-overlay" id="fileDropOverlay" aria-hidden="true">/);
  assert.ok(html.includes('class="file-drop-card"'), 'missing card container');
  const tileCount = (html.match(/class="file-drop-tile\b/g) || []).length;
  assert.equal(tileCount, 3, 'expected 3 rounded icon tiles');
  assert.ok(html.includes('文件或图片拖动到此处即可添加'), 'Chinese title missing');
  assert.ok(html.includes('图片限制：最多 8 张，每张 10MB'), 'real-limit subtext missing');
  assert.ok(html.includes('data-i18n="Drag files or images here to add them"'), 'title EN data-i18n missing');
  assert.ok(html.includes('data-i18n="Image limit: up to 8 images, 10 MB each"'), 'subtext EN data-i18n missing');
  assert.match(html, /<link rel="stylesheet" href="file-drop\.css\?v=20261220d">/);
  assert.ok(html.indexOf('file-drop.css') < html.indexOf('</head>'), 'stylesheet link must be in <head>');
  assert.ok(exists('dist/file-drop.css'), 'dist/file-drop.css is missing');
  assert.ok(html.includes('app.js?v=20261223a'), 'app.js cache-bust query should be bumped with the change');
  // Placed at the end of <body> so it sits above the app without affecting layout.
  assert.ok(html.indexOf('id="fileDropOverlay"') > html.indexOf('id="dialog"'), 'overlay should be near end of body');
  assert.ok(html.indexOf('id="fileDropOverlay"') < html.indexOf('</body>'));
});

test('file-drop.css hides the overlay by default, shows it on html[data-file-drop], and is theme-aware', () => {
  const css = read('dist/file-drop.css');
  assert.equal((css.match(/{/g) || []).length, (css.match(/}/g) || []).length, 'unbalanced CSS braces');
  const base = ruleBody(css, '.file-drop-overlay');
  assert.ok(base.includes('position: fixed;'), 'overlay must be fixed');
  assert.ok(base.includes('inset: 0;'), 'overlay must cover the window');
  assert.ok(base.includes('display: none;'), 'overlay must be hidden by default');
  assert.ok(base.includes('pointer-events: none;'), 'overlay must not block clicks/drops');
  assert.ok(base.includes('background: var(--fd-backdrop);'), 'overlay must dim the window');
  const zIndex = Number((base.match(/z-index:\s*(\d+)/) || [])[1]);
  assert.ok(zIndex >= 1000, `overlay z-index ${zIndex} should sit above the app`);
  const shown = ruleBody(css, 'html[data-file-drop] .file-drop-overlay');
  assert.ok(shown.includes('display: flex;'), 'overlay must display under html[data-file-drop]');
  // Theme-aware: neutral light dim plus a dark translucent dim (explicit dark theme
  // and prefers-color-scheme fallback).
  assert.ok(css.includes(':root[data-theme="dark"] .file-drop-overlay'), 'dark theme override missing');
  assert.ok(css.includes('@media (prefers-color-scheme: dark)'), 'prefers-color-scheme fallback missing');
  const lightBackdrop = (css.match(/--fd-backdrop:\s*rgba\(246, 246, 247/g) || []).length;
  const darkBackdrop = (css.match(/--fd-backdrop:\s*rgba\(8, 8, 9/g) || []).length;
  assert.ok(lightBackdrop >= 1 && darkBackdrop >= 2, 'light/dark translucent backdrops missing');
  assert.ok(base.includes('backdrop-filter: blur(4px);'), 'overlay should frost the backdrop');
  assert.ok(!css.includes('!important'), 'avoid !important in the new stylesheet');
  // DSH-like reference: 3 tiles + copy sit directly on the dimmed backdrop, with
  // no visible card/dialog box (transparent, borderless, shadowless).
  const card = ruleBody(css, '.file-drop-card');
  assert.ok(card.includes('background: transparent;'), 'card wrapper must be transparent (no card box)');
  assert.ok(card.includes('border: 0;'), 'card wrapper must have no border');
  assert.ok(card.includes('box-shadow: none;'), 'card wrapper must have no shadow');
  assert.ok(card.includes('border-radius: 0;'), 'card wrapper must have no radius');
  assert.ok(card.includes('flex-direction: column;') && card.includes('align-items: center;'), 'card should stay a centered column');
  // Typography/tiles per reference: 20px/600 title, 13px hint, 64px tiles/30px svg.
  const title = ruleBody(css, '.file-drop-title');
  assert.ok(title.includes('font-size: 20px;') && title.includes('font-weight: 600;'), 'title should be 20px/600');
  const hint = ruleBody(css, '.file-drop-hint');
  assert.ok(hint.includes('font-size: 13px;'), 'hint should be 13px');
  const tile = ruleBody(css, '.file-drop-tile');
  assert.ok(tile.includes('width: 64px;') && tile.includes('height: 64px;'), 'tiles should be 64px');
  const tileIcon = ruleBody(css, '.file-drop-tile svg');
  assert.ok(tileIcon.includes('width: 30px;') && tileIcon.includes('height: 30px;'), 'tile icons should be 30px');
  const tiles = ruleBody(css, '.file-drop-tiles');
  assert.ok(tiles.includes('gap: 16px;') && tiles.includes('margin-bottom: 8px;'), 'tiles spacing should be 16px/8px');
  // Readable foreground tokens on the dim layer (light + dark).
  assert.ok(base.includes('--fd-fg: #171717;') && base.includes('--fd-fg-subtle: rgba(23, 23, 23, 0.62);'));
  assert.ok(css.includes('--fd-fg: #f5f5f5;') && css.includes('--fd-fg-subtle: rgba(255, 255, 255, 0.66);'));
  // Card/tile/title/hint primitives exist for the visual design.
  for (const selector of ['.file-drop-card', '.file-drop-tiles', '.file-drop-tile', '.file-drop-title', '.file-drop-hint']) {
    assert.ok(css.includes(selector), `missing ${selector}`);
  }
  const reduced = ruleBody(css, '@media (prefers-reduced-motion: reduce)');
  assert.ok(reduced.includes('animation: none;'), 'reduced-motion fallback missing');
});

// ---------------------------------------------------------------------------
// Static contracts: app.js wiring
// ---------------------------------------------------------------------------

test('app.js detects file drags by dataTransfer Files, uses a drag depth counter and drops anywhere', () => {
  const app = read('dist/app.js');
  assert.ok(app.includes("Array.from(transfer.types||[]).includes('Files')"), 'Files type check missing');
  assert.ok(app.includes('fileDragDepth+=1'), 'dragenter must increment the depth counter');
  assert.ok(app.includes('fileDragDepth=Math.max(0,fileDragDepth-1)'), 'dragleave must decrement the depth counter');
  assert.ok(app.includes("event.relatedTarget===null"), 'leaving-window check missing');
  assert.ok(app.includes("document.addEventListener('dragenter'"), 'dragenter listener missing');
  assert.ok(app.includes("document.addEventListener('dragleave'"), 'dragleave listener missing');
  assert.ok(app.includes("document.addEventListener('dragend'"), 'dragend listener missing');
  assert.ok(app.includes("window.addEventListener('blur',hideFileDropOverlay)"), 'window blur must hide the overlay');
  assert.ok(app.includes("document.documentElement.dataset.fileDrop='true'"), 'overlay flag not set');
  assert.ok(app.includes('delete document.documentElement.dataset.fileDrop'), 'overlay flag not cleared');
  assert.ok(app.includes("document.dispatchEvent(new CustomEvent('budian-files',{detail:files}))"), 'budian-files dispatch missing');
  assert.ok(app.includes("const input=$('prompt');\n  if(input&&typeof input.focus==='function')input.focus();"), 'drop should focus #prompt');
  // The old zone-restricted check is gone; drops anywhere in the window are accepted.
  assert.ok(!app.includes("closest('#feed,#conversation,#prompt,#composerArea')"), 'old drop-zone restriction still present');
  // Overlay aria-hidden follows visibility.
  assert.ok(app.includes("overlay.setAttribute('aria-hidden','false')"), 'overlay should become aria-visible');
  assert.ok(app.includes("overlay.setAttribute('aria-hidden','true')"), 'overlay should become aria-hidden again');
});

test('effort drag reorder handling is preserved and never hijacked by file drops', () => {
  const app = read('dist/app.js');
  // Effort targets short-circuit before any file handling in dragover and drop.
  assert.ok(app.includes("const effortTarget=closestTarget(event,'[data-effort]');"), 'dragover effort guard missing');
  assert.ok(app.includes("if(effortTarget){event.preventDefault();return;}"), 'dragover effort early-return missing');
  assert.ok(app.includes("const effortDrop=closestTarget(event,'[data-effort]');"), 'drop effort guard missing');
  assert.ok(app.includes('if(effortDrop){hideFileDropOverlay();return;}'), 'drop effort early-return missing');
  // Existing reorder logic lives on.
  assert.ok(app.includes('efforts.splice(efforts.indexOf(draggedEffort),1);efforts.splice(to,0,draggedEffort);'), 'effort reorder logic missing');
  assert.ok(app.includes("draggedEffort=target&&target.dataset?target.dataset.effort:undefined;"), 'dragstart effort capture missing');
  // Settings-page effort drag ([data-settings-effort]) keeps its own handlers.
  const settings = read('dist/settings-page.js');
  assert.ok(settings.includes("closest('[data-settings-effort]')"), 'settings effort drag handler missing');
  assert.ok(settings.includes('draggedSettingLevel'), 'settings effort drag state missing');
});

test('workspace picker wiring uses the shared helper, Tauri bridge and error fallback', () => {
  const app = read('dist/app.js');
  assert.ok(app.includes("const picked=await invoke('pick_folder')"), 'pick_folder command not invoked');
  assert.ok(app.includes('window.__TAURI_INTERNALS__'), 'missing __TAURI_INTERNALS__ bridge detection');
  assert.ok(app.includes('window.__TAURI__&&window.__TAURI__.core'), 'missing legacy __TAURI__.core bridge detection');
  assert.ok(app.includes('function applyWorkspacePath(raw)'), 'shared applyWorkspacePath helper missing');
  assert.ok(app.includes('applyWorkspacePath(raw);break;'), 'workspacePathForm should reuse the shared helper');
  assert.ok(app.includes('applyWorkspacePath(picked)'), 'picker should reuse the shared helper');
  assert.ok(app.includes("toast(t('无法打开文件夹选择器，请手动输入路径'));"), 'picker failure toast missing');
  assert.ok(app.includes("case 'choose-folder': chooseWorkspaceFolder();break;"), 'add workspace entry not wired');
  // applyWorkspacePath carries the full switching contract.
  const helper = app.slice(app.indexOf('function applyWorkspacePath(raw)'), app.indexOf('// 桌面壳（Tauri）桥'));
  for (const token of [
    "if(!workspaceNames.includes(path))workspaceNames.push(path);",
    'homeWorkspace=path;',
    'window.budianWorkspacePath=path;',
    'textPreview=null;',
    'notifyActiveSession();',
    "localStorage.setItem('budian-workspaces',JSON.stringify(workspaceNames));",
    "fetch('/api/workspaces',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({path,create:false})})",
    'closeDialog();renderStrip();renderSessions();renderFeed();toast(t(\'工作区已切换\'));',
  ]) {
    assert.ok(helper.includes(token), `applyWorkspacePath missing: ${token}`);
  }
  // Picker results are OS paths (Windows included) so they are only normalised,
  // never rejected with the browser-input '/' rule.
  const picker = app.slice(app.indexOf('async function chooseWorkspaceFolder()'), app.indexOf('function referenceName(ref)'));
  assert.ok(picker.includes('applyWorkspacePath(picked);'));
  assert.ok(!picker.includes('startsWith'));
  assert.ok(app.includes("path=path.replace(/[\\\\/]+$/,'');"), 'trailing separator normalisation missing');
});

test('manual workspace dialog only prefills an absolute homeWorkspace', () => {
  const app = read('dist/app.js');
  const dialogBody = app.slice(app.indexOf('function openWorkspaceDialog(){'), app.indexOf('function addWorkspaceName(name)'));
  assert.ok(dialogBody.includes("const current=String(homeWorkspace||'').trim();"));
  assert.ok(dialogBody.includes("const currentPath=current.startsWith('/')?current:'';"), 'prefill guard missing');
  assert.ok(dialogBody.includes('escapeHTML(currentPath)'), 'guarded prefill not used');
  // Manual input still requires an absolute path.
  const submit = app.slice(app.indexOf("case 'workspacePathForm':"), app.indexOf("case 'workspaceForm':"));
  assert.ok(submit.includes("if(!raw.startsWith('/')){toast(t('请输入绝对路径'));$('workspacePath')?.focus();break;}"));
  assert.ok(submit.includes('applyWorkspacePath(raw);break;'));
});

test('overlay copy and picker error copy have English translations', () => {
  const app = read('dist/app.js');
  for (const pair of [
    "'文件或图片拖动到此处即可添加':'Drag files or images here to add them'",
    "'图片限制：最多 8 张，每张 10MB':'Image limit: up to 8 images, 10 MB each'",
    "'无法打开文件夹选择器，请手动输入路径':'Could not open the folder picker. Enter the path manually.'",
    "'工作区已切换':'Workspace switched'",
  ]) {
    assert.ok(app.includes(pair), `i18n pair missing: ${pair}`);
  }
});

// ---------------------------------------------------------------------------
// VM harness helpers: boot real dist scripts
// ---------------------------------------------------------------------------

function jsonResponse(data = {}) {
  return {
    ok: true,
    status: 200,
    headers: {get: () => 'application/json'},
    async text() { return JSON.stringify(data); },
    async json() { return data; },
  };
}

function bootApp(options = {}) {
  const h = createHarness();
  if (options.lang === 'en') h.localStorage.setItem('budian-lang', 'en');
  h.setFetchHandler(async (call) => {
    if (typeof options.fetch === 'function') {
      const custom = await options.fetch(call, h);
      if (custom) return custom;
    }
    return jsonResponse({});
  });
  if (options.bridge) {
    if (options.bridge.kind === 'legacy') h.context.__TAURI__ = {core: {invoke: options.bridge.invoke}};
    else h.context.__TAURI_INTERNALS__ = {invoke: options.bridge.invoke};
  }
  for (const name of ['i18n.js', 'app.js']) h.loadScript(name);
  h.bootDocument();
  return h;
}

async function bootAppReady(options) {
  const h = bootApp(options);
  await h.flushMicrotasks(20);
  return h;
}

function dropTarget(kind, name) {
  const target = {
    dataset: kind === 'effort' ? {effort: name} : kind === 'settingsEffort' ? {settingsEffort: name} : {},
    closest(selector) {
      if (selector === '[data-effort]') return kind === 'effort' ? target : null;
      return null;
    },
  };
  return target;
}

function dataTransfer(files = [], types) {
  return {
    types: types || (files.length ? ['Files'] : []),
    files,
    dropEffect: '',
  };
}

function dragEvent(target, dt, extra = {}) {
  const state = {prevented: false};
  const event = {
    target,
    dataTransfer: dt,
    relatedTarget: Object.prototype.hasOwnProperty.call(extra, 'relatedTarget') ? extra.relatedTarget : null,
    preventDefault() { state.prevented = true; },
    stopPropagation() {},
  };
  return {event, state};
}

function fileEventNames(h) {
  return JSON.parse(h.evalInContext('JSON.stringify(window.__fileDropEvents||[])'));
}

function registerFileEvents(h) {
  h.evalInContext(`
    window.__fileDropEvents=[];
    document.addEventListener('budian-files',event=>{
      window.__fileDropEvents.push((event.detail||[]).map(file=>file.name));
    });
  `);
}

function workspaceState(h) {
  return JSON.parse(h.evalInContext(`JSON.stringify({
    home: homeWorkspace,
    names: workspaceNames,
    path: window.budianWorkspacePath,
    saved: localStorage.getItem('budian-workspaces'),
    toast: document.getElementById('toast').textContent,
    dialogOpen: document.getElementById('dialog').open,
    dialogBody: document.getElementById('dialogBody').innerHTML,
    overlayAria: document.getElementById('fileDropOverlay').getAttribute('aria-hidden'),
    fileDrop: document.documentElement.dataset.fileDrop,
  })`));
}

function workspacePosts(h) {
  return h.fetchCalls.filter((call) => call.url === '/api/workspaces' && call.method === 'POST');
}

function forceFormData(h, values) {
  h.context.FormData = class FormData {
    constructor(form) { this._values = values || (form && form.__values) || {}; }
    has(name) { return Object.prototype.hasOwnProperty.call(this._values, name); }
    get(name) { return Object.prototype.hasOwnProperty.call(this._values, name) ? this._values[name] : ''; }
  };
}

// ---------------------------------------------------------------------------
// Behavior: full-window file drag/drop overlay
// ---------------------------------------------------------------------------

test('dragging files anywhere shows the overlay and dropping dispatches budian-files + focuses prompt', async () => {
  const h = await bootAppReady();
  registerFileEvents(h);
  let focused = 0;
  h.getElementById('prompt').focus = () => { focused += 1; };
  const before = workspaceState(h);
  assert.equal(before.fileDrop, undefined, 'overlay must start hidden');

  const outsideTarget = {closest() { return null; }}; // e.g. sidebar / inspector / settings page
  const dt = dataTransfer([{name: 'note.txt', type: 'text/plain'}, {name: 'shot.png', type: 'image/png'}]);

  // dragenter/dragover over a non-composer area: overlay appears.
  const enter = dragEvent(outsideTarget, dt);
  h.fireDocument('dragenter', enter.event);
  assert.equal(workspaceState(h).fileDrop, 'true');
  assert.equal(workspaceState(h).overlayAria, 'false');
  const over = dragEvent(outsideTarget, dt);
  h.fireDocument('dragover', over.event);
  assert.equal(over.state.prevented, true, 'dragover anywhere must allow dropping files');
  assert.equal(dt.dropEffect, 'copy');
  assert.equal(workspaceState(h).fileDrop, 'true');

  // Drop anywhere (outside the old #feed/#prompt zones) adds files and hides overlay.
  const drop = dragEvent(outsideTarget, dt);
  h.fireDocument('drop', drop.event);
  assert.equal(drop.state.prevented, true, 'drop must be consumed');
  assert.equal(workspaceState(h).fileDrop, undefined, 'overlay flag must clear after drop');
  assert.equal(workspaceState(h).overlayAria, 'true', 'overlay aria-hidden must be restored');
  assert.deepEqual(fileEventNames(h), [['note.txt', 'shot.png']], 'budian-files must carry dropped files');
  assert.equal(focused, 1, '#prompt should be focused after drop');
});

test('dropping files on the legacy composer/feed zone still works (e2e compatibility)', async () => {
  const h = await bootAppReady();
  registerFileEvents(h);
  // e2e-features dispatches dragover without dragenter, then drop, on #feed.
  const feedTarget = {closest() { return null; }};
  const dt = dataTransfer([{name: 'drop-me.txt', type: 'text/plain'}]);
  const over = dragEvent(feedTarget, dt);
  h.fireDocument('dragover', over.event);
  assert.equal(over.state.prevented, true);
  assert.equal(workspaceState(h).fileDrop, 'true', 'dragover alone must raise the overlay flag');
  const drop = dragEvent(feedTarget, dt);
  h.fireDocument('drop', drop.event);
  assert.equal(workspaceState(h).fileDrop, undefined);
  assert.deepEqual(fileEventNames(h), [['drop-me.txt']]);
});

test('dragleave uses a depth counter and leaving the window hides the overlay immediately', async () => {
  const h = await bootAppReady();
  const dt = dataTransfer([{name: 'a.txt', type: 'text/plain'}]);
  // Enter parent, then child (depth 2).
  h.fireDocument('dragenter', dragEvent({closest() { return null; }}, dt).event);
  h.fireDocument('dragenter', dragEvent({closest() { return null; }}, dt).event);
  assert.equal(workspaceState(h).fileDrop, 'true');
  // Leave parent into child: relatedTarget non-null -> depth 1, overlay stays.
  const move = dragEvent({closest() { return null; }}, dt, {relatedTarget: {}});
  h.fireDocument('dragleave', move.event);
  assert.equal(workspaceState(h).fileDrop, 'true', 'overlay must survive an enter/leave between child nodes');
  assert.equal(workspaceState(h).overlayAria, 'false');
  // Leave child to another node (non-null) -> depth 0 -> hidden.
  const leave = dragEvent({closest() { return null; }}, dt, {relatedTarget: {}});
  h.fireDocument('dragleave', leave.event);
  assert.equal(workspaceState(h).fileDrop, undefined, 'overlay must hide when the drag depth reaches zero');
  assert.equal(workspaceState(h).overlayAria, 'true');
  // Enter again and leave the window (relatedTarget null) -> hidden immediately.
  h.fireDocument('dragenter', dragEvent({closest() { return null; }}, dt).event);
  h.fireDocument('dragenter', dragEvent({closest() { return null; }}, dt).event);
  assert.equal(workspaceState(h).fileDrop, 'true');
  const leaveWindow = dragEvent({closest() { return null; }}, dt, {relatedTarget: null});
  h.fireDocument('dragleave', leaveWindow.event);
  assert.equal(workspaceState(h).fileDrop, undefined, 'leaving the window must hide the overlay even mid-counter');
  assert.equal(workspaceState(h).overlayAria, 'true');
});

test('dragend and window blur hide the overlay', async () => {
  const h = await bootAppReady();
  const dt = dataTransfer([{name: 'a.txt', type: 'text/plain'}]);
  h.fireDocument('dragenter', dragEvent({closest() { return null; }}, dt).event);
  assert.equal(workspaceState(h).fileDrop, 'true');
  h.fireDocument('dragend', {target: {dataset: {}}, dataTransfer: dt});
  assert.equal(workspaceState(h).fileDrop, undefined, 'dragend must hide the overlay');
  h.fireDocument('dragenter', dragEvent({closest() { return null; }}, dt).event);
  assert.equal(workspaceState(h).fileDrop, 'true');
  h.fireWindow('blur', {});
  assert.equal(workspaceState(h).fileDrop, undefined, 'window blur must hide the overlay');
  assert.equal(workspaceState(h).overlayAria, 'true');
});

test('dropping without files or dragging non-file content does not raise the overlay or dispatch files', async () => {
  const h = await bootAppReady();
  registerFileEvents(h);
  const target = {closest() { return null; }};
  // Text drag (no Files type) across the window.
  const textDt = dataTransfer([], ['text/plain']);
  const overText = dragEvent(target, textDt);
  h.fireDocument('dragenter', overText.event);
  h.fireDocument('dragover', overText.event);
  assert.equal(overText.state.prevented, false, 'non-file drags must keep default behavior');
  assert.equal(workspaceState(h).fileDrop, undefined, 'non-file drags must not show the file overlay');
  assert.equal(workspaceState(h).overlayAria, null, 'overlay aria-hidden untouched on non-file drags');
  // A drop event with no files is ignored.
  const dropNoFiles = dragEvent(target, dataTransfer([], []));
  h.fireDocument('drop', dropNoFiles.event);
  assert.equal(dropNoFiles.state.prevented, false);
  assert.deepEqual(fileEventNames(h), []);
});

test('effort drag reorder still works and never shows the file overlay', async () => {
  const h = await bootAppReady();
  registerFileEvents(h);
  // Arrange effort state + DOM children so the existing reorder logic can run.
  h.evalInContext(`
    efforts = ['low','high','max'];
    window.__effortsEl = document.getElementById('efforts');
    window.__effortsEl.children = efforts.map(name => ({dataset:{effort:name}}));
  `);
  const textDt = dataTransfer([], ['text/plain']);
  const from = dropTarget('effort', 'max');
  const to = dropTarget('effort', 'low');

  h.fireDocument('dragstart', {target: from, dataTransfer: textDt});
  // dragover on the effort chip keeps its early-return (preventDefault, no overlay).
  const over = dragEvent(to, textDt);
  h.fireDocument('dragover', over.event);
  assert.equal(over.state.prevented, true, 'effort dragover must still call preventDefault');
  assert.equal(workspaceState(h).fileDrop, undefined, 'effort drag must not raise the file overlay');
  assert.equal(workspaceState(h).overlayAria, null, 'effort drag must not touch the overlay');

  const drop = dragEvent(to, textDt);
  h.fireDocument('drop', drop.event);
  assert.equal(drop.state.prevented, true);
  assert.equal(h.evalInContext("JSON.stringify(efforts)"), JSON.stringify(['max', 'low', 'high']), 'effort reorder must still happen');
  assert.deepEqual(fileEventNames(h), [], 'effort drop must not dispatch budian-files');
  assert.equal(workspaceState(h).fileDrop, undefined);
});

test('file drops on an effort chip are not hijacked; settings effort drag is untouched', async () => {
  const h = await bootAppReady();
  registerFileEvents(h);
  const effort = dropTarget('effort', 'high');
  const fileDt = dataTransfer([{name: 'x.txt', type: 'text/plain'}]);
  const over = dragEvent(effort, fileDt);
  h.fireDocument('dragover', over.event);
  assert.equal(over.state.prevented, true);
  assert.equal(workspaceState(h).fileDrop, undefined, 'file hover over an effort chip must not raise the overlay');
  const drop = dragEvent(effort, fileDt);
  h.fireDocument('drop', drop.event);
  assert.deepEqual(fileEventNames(h), [], 'file drop over [data-effort] is left to the effort handler');
  assert.equal(workspaceState(h).fileDrop, undefined);

  // Settings effort drags use data-settings-effort + their own handlers.
  const settingsFrom = dropTarget('settingsEffort', 'max');
  const settingsTo = dropTarget('settingsEffort', 'low');
  h.fireDocument('dragstart', {target: settingsFrom, dataTransfer: textDt()});
  const sOver = dragEvent(settingsTo, textDt());
  h.fireDocument('dragover', sOver.event);
  assert.equal(sOver.state.prevented, false, 'app.js must not intercept settings effort drags');
  assert.equal(workspaceState(h).fileDrop, undefined);
  function textDt() { return dataTransfer([], ['text/plain']); }
});

// ---------------------------------------------------------------------------
// Behavior: "Add workspace" native folder picker
// ---------------------------------------------------------------------------

function pickerHarness(returnValue, options = {}) {
  const calls = [];
  let mode = 'resolve';
  const invoke = async (cmd, args) => {
    calls.push([cmd, args]);
    if (mode === 'reject') throw new Error('picker failed');
    return typeof returnValue === 'function' ? returnValue() : returnValue;
  };
  return {calls, invoke, setMode(next) { mode = next; }};
}

test('browser without Tauri bridge opens the manual dialog (no pick_folder call) and guards prefill', async () => {
  const h = await bootAppReady();
  h.evalInContext("homeWorkspace='/tmp'; workspaceNames=['/tmp'];");
  await h.evalInContext('chooseWorkspaceFolder()');
  await h.flushMicrotasks(5);
  let state = workspaceState(h);
  assert.equal(state.dialogOpen, true, 'browser fallback must open the manual dialog');
  assert.ok(state.dialogBody.includes('workspacePathForm'), 'manual workspace form missing');
  assert.ok(state.dialogBody.includes('value="/tmp"'), 'absolute homeWorkspace should be prefilled');
  assert.equal(workspacePosts(h).length, 0, 'opening the dialog must not POST a workspace');
  h.evalInContext('closeDialog()');

  // A workspace name like "不点 AI" is not a path and must not be prefilled.
  h.evalInContext("homeWorkspace='不点 AI'; workspaceNames=['不点 AI'];");
  await h.evalInContext('chooseWorkspaceFolder()');
  await h.flushMicrotasks(5);
  state = workspaceState(h);
  assert.ok(state.dialogBody.includes('workspacePathForm'));
  assert.ok(!state.dialogBody.includes('value="不点 AI"'), 'non-absolute workspace name must not be prefilled');
  assert.ok(state.dialogBody.includes('value=""'), 'prefill should be empty for non-absolute workspaces');
});

test('Tauri __TAURI_INTERNALS__ bridge: pick_folder result is normalised and fully applied', async () => {
  const picker = pickerHarness('/Users/me/proj/');
  const h = await bootAppReady({bridge: {kind: 'internals', invoke: picker.invoke}});
  h.evalInContext("homeWorkspace='不点 AI'; workspaceNames=['不点 AI']; window.budianWorkspacePath=''; textPreview='x';");
  await h.evalInContext('chooseWorkspaceFolder()');
  await h.flushMicrotasks(10);
  assert.deepEqual(JSON.parse(JSON.stringify(picker.calls)), [['pick_folder', null]]);
  const state = workspaceState(h);
  assert.equal(state.home, '/Users/me/proj', 'trailing slash should be stripped off the picked path');
  assert.deepEqual(state.names, ['不点 AI', '/Users/me/proj']);
  assert.equal(state.path, '/Users/me/proj');
  assert.equal(state.saved, JSON.stringify(['不点 AI', '/Users/me/proj']));
  assert.equal(state.toast, '工作区已切换');
  assert.equal(state.dialogOpen, false);
  const posts = workspacePosts(h);
  assert.equal(posts.length, 1, 'picked path should be posted to /api/workspaces');
  assert.deepEqual(JSON.parse(posts[0].body), {path: '/Users/me/proj', create: false});
});

test('legacy __TAURI__.core bridge works; Windows/root paths are accepted without the "/" rule', async () => {
  let next = 'C:\\Users\\me\\proj\\';
  const picker = pickerHarness(() => next);
  const h = await bootAppReady({bridge: {kind: 'legacy', invoke: picker.invoke}});
  h.evalInContext("homeWorkspace='不点 AI'; workspaceNames=['不点 AI'];");
  await h.evalInContext('chooseWorkspaceFolder()');
  await h.flushMicrotasks(10);
  assert.equal(picker.calls.length, 1);
  assert.equal(picker.calls[0][0], 'pick_folder');
  let state = workspaceState(h);
  assert.equal(state.home, 'C:\\Users\\me\\proj', 'Windows picker path must be accepted and normalised');
  assert.equal(state.path, 'C:\\Users\\me\\proj');
  assert.deepEqual(JSON.parse(workspacePosts(h)[0].body), {path: 'C:\\Users\\me\\proj', create: false});

  // Root path must not lose its slash.
  next = '/';
  await h.evalInContext('chooseWorkspaceFolder()');
  await h.flushMicrotasks(10);
  state = workspaceState(h);
  assert.equal(state.home, '/', 'root path must be preserved');
  assert.equal(state.names.includes('/'), true);
  assert.deepEqual(JSON.parse(workspacePosts(h)[1].body), {path: '/', create: false});
});

test('cancelling the picker (null / undefined / empty) is a silent no-op', async () => {
  const picker = pickerHarness(null);
  const h = await bootAppReady({bridge: {kind: 'internals', invoke: picker.invoke}});
  h.evalInContext("homeWorkspace='/Users/me/base'; workspaceNames=['/Users/me/base']; window.budianWorkspacePath='';");
  const before = workspaceState(h);
  for (const value of [null, undefined, '']) {
    picker.setMode('resolve');
    h.context.__TAURI_INTERNALS__ = {invoke: async (cmd, args) => { picker.calls.push([cmd, args]); return value; }};
    await h.evalInContext('chooseWorkspaceFolder()');
    await h.flushMicrotasks(5);
  }
  const after = workspaceState(h);
  assert.equal(after.home, before.home);
  assert.deepEqual(after.names, before.names);
  assert.equal(after.path, '');
  assert.equal(after.toast, before.toast, 'cancel must not toast');
  assert.equal(after.dialogOpen, false, 'cancel must not open the manual dialog');
  assert.equal(after.saved, before.saved);
  assert.equal(workspacePosts(h).length, 0, 'cancel must not POST a workspace');
  assert.equal(picker.calls.length, 3);
});

test('invoke failure shows an error toast, opens the fallback dialog and leaves state unchanged', async () => {
  const picker = pickerHarness(null);
  picker.setMode('reject');
  const h = await bootAppReady({bridge: {kind: 'internals', invoke: picker.invoke}});
  h.evalInContext("homeWorkspace='/Users/me/base'; workspaceNames=['/Users/me/base']; window.budianWorkspacePath='';");
  await h.evalInContext('chooseWorkspaceFolder()');
  await h.flushMicrotasks(10);
  const state = workspaceState(h);
  assert.equal(state.toast, '无法打开文件夹选择器，请手动输入路径');
  assert.equal(state.dialogOpen, true, 'failure must fall back to the manual dialog');
  assert.ok(state.dialogBody.includes('workspacePathForm'));
  assert.ok(state.dialogBody.includes('value="/Users/me/base"'), 'fallback prefill should use the absolute homeWorkspace');
  assert.equal(state.home, '/Users/me/base');
  assert.deepEqual(state.names, ['/Users/me/base']);
  assert.equal(state.path, '');
  assert.equal(workspacePosts(h).length, 0, 'failed picker must not POST');
});

test('__TAURI_INTERNALS__ takes priority when both bridges exist', async () => {
  const internals = [];
  const legacy = [];
  const h = await bootAppReady({
    bridge: {kind: 'internals', invoke: async (cmd) => { internals.push(cmd); return '/Users/me/internal'; }},
  });
  h.context.__TAURI__ = {core: {invoke: async (cmd) => { legacy.push(cmd); return '/Users/me/legacy'; }}};
  await h.evalInContext('chooseWorkspaceFolder()');
  await h.flushMicrotasks(10);
  assert.deepEqual(internals, ['pick_folder']);
  assert.deepEqual(legacy, []);
  assert.equal(workspaceState(h).home, '/Users/me/internal');
});

test('manual workspace form reuses applyWorkspacePath and keeps the absolute-path validation', async () => {
  const h = await bootAppReady();
  h.evalInContext("homeWorkspace='不点 AI'; workspaceNames=['不点 AI']; window.budianWorkspacePath='';");
  forceFormData(h, {path: '/Users/me/manual/'});
  h.fireDocument('submit', {target: {id: 'workspacePathForm', elements: {path: {name: 'path', value: '/Users/me/manual/'}}}});
  await h.flushMicrotasks(10);
  let state = workspaceState(h);
  assert.equal(state.home, '/Users/me/manual', 'manual path should be normalised through the shared helper');
  assert.equal(state.path, '/Users/me/manual');
  assert.equal(state.toast, '工作区已切换');
  assert.deepEqual(state.names, ['不点 AI', '/Users/me/manual']);
  assert.equal(workspacePosts(h).length, 1);
  assert.deepEqual(JSON.parse(workspacePosts(h)[0].body), {path: '/Users/me/manual', create: false});

  // Relative manual input is still rejected before touching state.
  forceFormData(h, {path: 'relative/dir'});
  h.fireDocument('submit', {target: {id: 'workspacePathForm', elements: {path: {name: 'path', value: 'relative/dir'}}}});
  await h.flushMicrotasks(5);
  state = workspaceState(h);
  assert.equal(state.home, '/Users/me/manual', 'relative path must not switch workspace');
  assert.equal(state.toast, '请输入绝对路径');
  assert.equal(workspacePosts(h).length, 1, 'relative path must not POST');
});

test('English mode translates the overlay copy, picker error and workspace toast', async () => {
  const picker = pickerHarness(null);
  picker.setMode('reject');
  const h = await bootAppReady({lang: 'en', bridge: {kind: 'internals', invoke: picker.invoke}});
  assert.equal(h.evalInContext("t('文件或图片拖动到此处即可添加')"), 'Drag files or images here to add them');
  assert.equal(h.evalInContext("t('图片限制：最多 8 张，每张 10MB')"), 'Image limit: up to 8 images, 10 MB each');
  assert.equal(h.evalInContext("t('工作区已切换')"), 'Workspace switched');
  assert.equal(h.evalInContext("t('无法打开文件夹选择器，请手动输入路径')"), 'Could not open the folder picker. Enter the path manually.');
  await h.evalInContext('chooseWorkspaceFolder()');
  await h.flushMicrotasks(10);
  assert.equal(workspaceState(h).toast, 'Could not open the folder picker. Enter the path manually.');
});

// ---------------------------------------------------------------------------
// Runner
// ---------------------------------------------------------------------------

let failed = 0;
for (const {name, fn} of tests) {
  try {
    await fn();
    console.log(`ok - ${name}`);
  } catch (error) {
    failed += 1;
    console.error(`not ok - ${name}`);
    console.error(String(error && error.stack ? error.stack : error));
  }
}
console.log(`\n${tests.length - failed}/${tests.length} desktop UX checks passed`);
if (failed) process.exitCode = 1;
