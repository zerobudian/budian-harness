// Browser-free contracts for the scroll-to-bottom button and auto-follow.
import assert from 'node:assert/strict';
import fs from 'node:fs';
import vm from 'node:vm';
import {fileURLToPath} from 'node:url';

const file = p => fs.readFileSync(fileURLToPath(new URL(p, import.meta.url)), 'utf8');
const app = file('../../dist/app.js');
const bridge = file('../../dist/api-bridge.js');
const html = file('../../dist/index.html');
const css = file('../../dist/zd-conversation.css');

// --- markup / styles ---
assert.ok(/id="scrollBottom"[^>]*class="scroll-bottom"/.test(html), 'button exists in index.html');
assert.ok(/id="scrollBottom"[^>]*hidden/.test(html), 'button hidden by default');
assert.ok(html.includes('data-i18n-aria="Back to bottom"'));
assert.ok(css.includes('#app .scroll-bottom'));
assert.ok(css.includes('.scroll-bottom[hidden] { display: none; }'));

// --- helper behaviour in an isolated VM (same source as dist/app.js) ---
const start = app.indexOf('function isNearScrollEnd(');
const end = app.indexOf('function renderRunTrace(');
assert.ok(start >= 0 && end > start, 'helper block located');
const helper = app.slice(start, end);
const feed = {scrollHeight: 1000, clientHeight: 400, scrollTop: 600};
const button = {hidden: false};
const ctx = {
  isHome: false,
  $: id => (id === 'feed' ? feed : id === 'scrollBottom' ? button : null),
};
vm.createContext(ctx);
vm.runInContext(
  helper + '\nthis.api={isNearScrollEnd,updateScrollBottomButton,scrollFeedToBottom,FEED_FOLLOW_THRESHOLD};',
  ctx,
);
const {api} = ctx;
assert.equal(api.FEED_FOLLOW_THRESHOLD, 48);

api.updateScrollBottomButton();
assert.equal(button.hidden, true, 'at bottom: button hidden');

feed.scrollTop = 200; // 400px from the bottom
api.updateScrollBottomButton();
assert.equal(button.hidden, false, 'scrolled up: button shown');

feed.scrollTop = 552; // exactly 48px away counts as following
api.updateScrollBottomButton();
assert.equal(button.hidden, true, 'within threshold: hidden');

feed.scrollTop = 550; // 50px away: no longer following
api.updateScrollBottomButton();
assert.equal(button.hidden, false, 'beyond threshold: shown');

ctx.isHome = true;
api.updateScrollBottomButton();
assert.equal(button.hidden, true, 'home mode: hidden');
ctx.isHome = false;

feed.scrollTop = 120;
api.scrollFeedToBottom();
assert.equal(feed.scrollTop, feed.scrollHeight, 'click jumps to bottom');
assert.equal(button.hidden, true, 'after jump: hidden');

// --- wiring contracts ---
assert.ok(app.includes("button.addEventListener('click',scrollFeedToBottom)"));
assert.ok(app.includes("feed.addEventListener('scroll',updateScrollBottomButton,{passive:true})"));
assert.ok(app.includes('const follow=!sameView||(!replaying&&isNearScrollEnd(feed,48));'),
  'renderFeed keeps auto-follow when the reader stays at the bottom');
assert.ok(app.includes('if(!isHome&&!replaying)feed.scrollTop=follow?feed.scrollHeight:scrollTop;\n  updateScrollBottomButton();'));
assert.ok(app.includes('updateScrollBottomButton();\n    if($(\'feed\').scrollTop<=80'), 'scroll handler refreshes button');
assert.ok(bridge.includes('if (feed.scrollHeight - feed.clientHeight - feed.scrollTop > 48) return;'),
  'maybeScroll must not yank a reader who scrolled up');

console.log('scroll follow contracts: PASS');
