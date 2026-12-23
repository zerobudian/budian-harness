// Quick commands: settings persistence API is covered by pytest; this script
// exercises the real dist scripts in the VM harness for the # picker and the
// settings-page management UI.
import assert from "node:assert/strict";
import fs from "node:fs";
import { createRequire } from "node:module";
import { fileURLToPath } from "node:url";

const require = createRequire(import.meta.url);
const { createHarness } = require("../tests/fixtures/phase3_harness.js");
const root = new URL("../../", import.meta.url);
const read = (rel) => fs.readFileSync(fileURLToPath(new URL(rel, root)), "utf8");

const tests = [];
function test(name, fn) {
  tests.push({ name, fn });
}

function jsonResponse(data, status = 200) {
  return {
    ok: status >= 200 && status < 300,
    status,
    headers: { get: () => "application/json" },
    async json() { return data; },
    async text() { return JSON.stringify(data); },
  };
}

function loadHarness({ lang = "zh", fetchHandler } = {}) {
  const h = createHarness();
  if (lang === "en") h.localStorage.setItem("budian-lang", "en");
  h.setFetchHandler(fetchHandler || (async () => jsonResponse({})));
  for (const name of ["i18n.js", "app.js", "model-picker.js", "settings-page.js"]) {
    h.loadScript(name);
  }
  return h;
}

function typePrompt(h, value) {
  const prompt = h.getElementById("prompt");
  prompt.value = value;
  prompt.dispatchEvent({ type: "input" });
  return { prompt, suggestions: h.getElementById("suggestions") };
}

function clickQuickCommand(h, id) {
  const buttonEl = {
    dataset: { do: "quick-command", value: id },
    closest(selector) {
      return selector === "[data-do]" ? buttonEl : null;
    },
  };
  const target = {
    closest(selector) {
      if (selector === "[data-do]") return buttonEl;
      if (selector === "#suggestions") return buttonEl;
      return null;
    },
  };
  h.fireDocument("click", { target });
}

test("dist ships the quick-command settings tab, picker, styles, and cache bumps", () => {
  const app = read("dist/app.js");
  const settings = read("dist/settings-page.js");
  const index = read("dist/index.html");
  const css = read("dist/model-picker.css");

  assert.ok(app.includes("const FALLBACK_QUICK_COMMANDS="));
  assert.ok(app.includes("text.match(/#([^\\s#]*)$/)"));
  assert.ok(app.includes("case 'quick-command'"));
  assert.ok(settings.includes("快捷指令:renderQuickCommandSettings"));
  assert.ok(settings.includes("id=\"quickCommandForm\""));
  assert.ok(settings.includes("data-do=\"toggle-quick-command\""));
  assert.ok(settings.includes("button('delete-quick-command'"));
  assert.ok(settings.includes("'快捷指令':'Quick commands'"));
  assert.ok(css.includes(".settings-page .quick-command-list"));
  assert.ok(css.includes(".settings-page .quick-command-toggle"));
  assert.ok(index.includes("model-picker.css?v=20261223b"));
  assert.ok(index.includes("app.js?v=20261223b"));
  assert.ok(index.includes("settings-page.js?v=20261224b"));
});

test("built-in presets include the bilingual fuck prompt and audit/review prompts", () => {
  const h = loadHarness();
  const commands = h.evalInContext(
    "basicSettings.quick_commands.map(command => ({...command}))"
  );
  const byTrigger = Object.fromEntries(commands.map((command) => [command.trigger, command]));
  assert.deepEqual(
    [...commands.map((command) => command.trigger)],
    ["fuck", "review", "code-audit", "ui-audit"]
  );
  assert.ok(byTrigger.fuck.prompt.includes("你这个死脑筋的傻逼 coding agent"));
  assert.ok(byTrigger.fuck.prompt.includes("少废话、少浪费 token、少让我重复"));
  assert.ok(byTrigger.fuck.prompt_en.startsWith("You stubborn, fucking idiot coding agent!"));
  assert.ok(byTrigger.fuck.prompt_en.includes("stop wasting tokens"));
  assert.ok(byTrigger.review.prompt.includes("审视你刚才的回答"));
  assert.ok(byTrigger.review.prompt_en.includes("review your previous answer"));
  assert.ok(byTrigger["code-audit"].prompt.includes("对相关代码做一次严格审计"));
  assert.ok(byTrigger["ui-audit"].prompt.includes("对界面做一次严格审计"));
  assert.ok(commands.every((command) => command.preset === true && command.enabled === true));
});

test("# opens a quick-command popup and filters enabled commands by trigger", () => {
  const h = loadHarness();

  let { suggestions } = typePrompt(h, "请帮我 #re");
  assert.equal(suggestions.hidden, false);
  assert.equal(suggestions.dataset.mode, "quick");
  assert.ok(suggestions.innerHTML.includes("快捷指令"));
  assert.ok(suggestions.innerHTML.includes("#review"));
  assert.ok(!suggestions.innerHTML.includes("#fuck"));
  assert.ok(suggestions.innerHTML.includes("审视你刚才的回答"));

  ({ suggestions } = typePrompt(h, "#fu"));
  assert.ok(suggestions.innerHTML.includes("#fuck"));
  assert.ok(!suggestions.innerHTML.includes("#review"));
  assert.ok(suggestions.innerHTML.includes("data-do=\"quick-command\""));
  assert.ok(suggestions.innerHTML.includes("data-value=\"preset-fuck\""));

  h.evalInContext(
    "basicSettings.quick_commands=basicSettings.quick_commands.map(command=>command.id==='preset-fuck'?{...command,enabled:false}:command);"
  );
  ({ suggestions } = typePrompt(h, "#fuck"));
  assert.ok(!suggestions.innerHTML.includes("#fuck"));
  assert.ok(suggestions.innerHTML.includes("没有找到匹配的快捷指令"));

  h.evalInContext(
    "basicSettings.quick_commands=basicSettings.quick_commands.map(command=>({...command,enabled:false}));"
  );
  ({ suggestions } = typePrompt(h, "#"));
  assert.ok(suggestions.innerHTML.includes("没有启用的快捷指令"));

  const { suggestions: closed } = typePrompt(h, "#fuck ");
  assert.equal(closed.hidden, true);
});

test("selecting a quick command replaces the # token with the full prompt", () => {
  const h = loadHarness();
  const { prompt, suggestions } = typePrompt(h, "请帮我 #fu");
  assert.equal(suggestions.hidden, false);
  clickQuickCommand(h, "preset-fuck");
  const expected = h.evalInContext(
    "basicSettings.quick_commands.find(command=>command.id==='preset-fuck').prompt"
  );
  assert.equal(prompt.value, "请帮我 " + expected);
  assert.equal(suggestions.hidden, true);
});

test("English UI shows the English preset prompt and no untranslated Chinese labels", () => {
  const h = loadHarness({ lang: "en" });
  const { suggestions } = typePrompt(h, "#fuck");
  assert.ok(suggestions.innerHTML.includes("Quick commands"));
  assert.ok(suggestions.innerHTML.includes("You stubborn, fucking idiot coding agent!"));
  assert.ok(!suggestions.innerHTML.includes("死脑筋"));
  assert.ok(!suggestions.innerHTML.includes("快捷指令"));

  const html = h.evalInContext("renderQuickCommandSettings()");
  assert.ok(html.includes("Quick commands"));
  assert.ok(html.includes("You stubborn, fucking idiot coding agent!"));
  assert.ok(html.includes("Add quick command"));
  assert.ok(html.includes("Trigger"));
  assert.ok(html.includes("Preset"));
  assert.ok(!/[\u4e00-\u9fff]/.test(html), "English quick-command settings should not contain Chinese");
});

test("settings tab mounts quick commands and add/toggle/delete persist through the API", async () => {
  const fetchCalls = [];
  const h = loadHarness({
    fetchHandler: async (call) => {
      fetchCalls.push(call);
      if (call.method === "PUT" && call.url === "/api/settings/basic") {
        return jsonResponse({ quick_commands: JSON.parse(call.body).quick_commands });
      }
      return jsonResponse({});
    },
  });
  h.evalInContext("$('settingsPage').hidden=false; settingsTab='快捷指令'; renderSettings();");
  const mounted = h.evalInContext("$('settingsPageBody').innerHTML");
  assert.ok(mounted.includes('data-value="快捷指令"'));
  assert.ok(mounted.includes('id="quickCommandForm"'));
  assert.ok(mounted.includes("#fuck"));
  assert.ok(mounted.includes("预设"));

  const toggled = await h.evalAsync("toggleQuickCommand('preset-fuck')");
  assert.equal(toggled, true);
  let putBody = JSON.parse(fetchCalls.at(-1).body);
  assert.equal(putBody.quick_commands.find((command) => command.id === "preset-fuck").enabled, false);
  assert.equal(h.evalInContext("basicSettings.quick_commands[0].enabled"), false);

  const added = await h.evalAsync("addQuickCommandFromInputs('  #deploy ', '  先检查后发布  ')");
  assert.equal(added, true);
  putBody = JSON.parse(fetchCalls.at(-1).body);
  const custom = putBody.quick_commands.find((command) => command.trigger === "deploy");
  assert.ok(custom);
  assert.equal(custom.prompt, "先检查后发布");
  assert.equal(custom.enabled, true);
  assert.equal(custom.preset, false);
  assert.equal(custom.prompt_en, "");
  assert.equal(h.evalInContext("$('quickCommandTrigger').value"), "");
  assert.equal(h.evalInContext("$('quickCommandPrompt').value"), "");

  const beforeDuplicate = fetchCalls.length;
  const duplicate = await h.evalAsync("addQuickCommandFromInputs('review', '重复')");
  assert.equal(duplicate, false);
  assert.equal(fetchCalls.length, beforeDuplicate);

  const { prompt, suggestions } = typePrompt(h, "#dep");
  assert.ok(suggestions.innerHTML.includes("#deploy"));
  assert.ok(!suggestions.innerHTML.includes("#fuck"));
  clickQuickCommand(h, custom.id);
  assert.equal(prompt.value, "先检查后发布");

  const deleted = await h.evalAsync("deleteQuickCommand('preset-ui-audit')");
  assert.equal(deleted, true);
  putBody = JSON.parse(fetchCalls.at(-1).body);
  assert.ok(!putBody.quick_commands.some((command) => command.id === "preset-ui-audit"));
});

test("settings action wiring handles toggle and rollback keeps the previous state", async () => {
  const h = loadHarness({
    fetchHandler: async (call) => {
      if (call.method === "PUT") {
        return jsonResponse({ detail: "save failed" }, 500);
      }
      return jsonResponse({});
    },
  });
  h.evalInContext("$('settingsPage').hidden=false;");
  const handled = h.evalInContext(
    "handleSettingsPageAction('toggle-quick-command','preset-fuck',null)"
  );
  assert.equal(handled, true);
  await h.flushMicrotasks(12);
  assert.equal(h.evalInContext("basicSettings.quick_commands.find(command=>command.id==='preset-fuck').enabled"), true);
});

let failed = 0;
for (const { name, fn } of tests) {
  try {
    await fn();
    process.stdout.write("ok - " + name + "\n");
  } catch (error) {
    failed += 1;
    process.stdout.write("not ok - " + name + "\n" + ((error && error.stack) || error) + "\n");
  }
}
if (failed) {
  process.stdout.write(`\n${failed}/${tests.length} quick-command checks failed\n`);
  process.exitCode = 1;
} else {
  process.stdout.write(`\n${tests.length}/${tests.length} quick-command checks passed\n`);
}
