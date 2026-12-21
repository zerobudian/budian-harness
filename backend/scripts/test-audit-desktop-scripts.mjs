#!/usr/bin/env node
// Desktop scripts/pet regression contracts (no browser, PyInstaller or network):
// 1. Rust pet window size clamp matches frontend/docs 48..72 (default 48);
// 2. build-sidecar.sh resolves relative output dirs before `cd "$work"`, uses a
//    private `mktemp -d` work dir cleaned by an EXIT trap, and survives parallel
//    dry-run builds without deleting each other's temp dirs or the output;
// 3. E2E scripts default evidence output to portable `os.tmpdir()/budian-e2e-evidence`
//    (never a hardcoded host-specific audit evidence path) and parse cleanly.
import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { spawn, spawnSync } from 'node:child_process';
import { fileURLToPath } from 'node:url';

const HERE = path.dirname(fileURLToPath(import.meta.url));
const ROOT = path.resolve(HERE, '..', '..');
const read = (rel) => fs.readFileSync(path.join(ROOT, rel), 'utf8');

// ---------- 1) pet size clamp contract ----------
{
  const lib = read('src-tauri/src/lib.rs');
  const clamps = [...lib.matchAll(/size\.clamp\(([0-9.]+),\s*([0-9.]+)\)/g)].map((match) => [
    Number(match[1]),
    Number(match[2]),
  ]);
  assert.deepEqual(clamps, [[48, 72], [48, 72]], 'Rust xiaolan clamp must be 48..72 in both commands');
  assert.doesNotMatch(lib, /size\.clamp\(64\.0,\s*144\.0\)/);

  const host = read('dist/xiaolan.js');
  const pet = read('dist/xiaolan/pet.js');
  assert.ok(host.includes('size: 48'), 'frontend host default size must be 48');
  assert.ok(host.includes('48, 72'), 'frontend host clamp must be 48..72');
  assert.ok(pet.includes('size: 48'), 'pet page default size must be 48');
  assert.ok(pet.includes('48, 72'), 'pet page clamp must be 48..72');
}

// ---------- 2) build-sidecar.sh contract ----------
const scriptPath = path.join(ROOT, 'desktop/build-sidecar.sh');
{
  const syntax = spawnSync('bash', ['-n', scriptPath], { encoding: 'utf8' });
  assert.equal(syntax.status, 0, syntax.stderr);

  const script = read('desktop/build-sidecar.sh');
  assert.ok(script.includes('out_arg="${1:-$repo/src-tauri/binaries}"'), 'default output dir must be preserved');
  assert.ok(script.includes('mkdir -p -- "$out_arg"'), 'output dir must be created before resolving');
  assert.ok(script.includes('out_dir="$(cd "$out_arg" && pwd)"'), 'output dir must resolve to absolute path');
  const resolveAt = script.indexOf('out_dir="$(cd "$out_arg" && pwd)"');
  const cdWorkAt = script.indexOf('\ncd "$work"\n');
  assert.ok(resolveAt > 0 && cdWorkAt > resolveAt, 'out_dir must be resolved before cd "$work"');
  assert.match(script, /work="\$\(mktemp -d "\$\{TMPDIR:-\/tmp\}\/budian-sidecar-build\.XXXXXX"\)"/);
  assert.ok(script.includes('trap cleanup EXIT'), 'temp work dir must be cleaned via EXIT trap');
  assert.ok(!script.includes('rm -rf "$work"'), 'must not rm -rf a fixed shared work dir');
  assert.ok(script.includes('rm -rf -- "$work"'), 'cleanup must only remove the private work dir');
}

const FAKE_PYTHON = `#!/usr/bin/env bash
set -eu
if [ "\${1:-}" = "-c" ]; then
  exit 0
fi
if [ "\${1:-}" = "-m" ] && [ "\${2:-}" = "venv" ]; then
  if [ -n "\${FAKE_LOG:-}" ]; then
    printf '%s\\n' "\$3" >> "\$FAKE_LOG"
  fi
  mkdir -p "\$3/bin"
  cp "\$0" "\$3/bin/python"
  chmod +x "\$3/bin/python"
  exit 0
fi
if [ "\${1:-}" = "-m" ] && [ "\${2:-}" = "pip" ]; then
  exit 0
fi
if [ "\${1:-}" = "-m" ] && [ "\${2:-}" = "budian_harness.browser_bootstrap" ]; then
  printf '%s\\n' "\$FAKE_BROWSER_TOOL"
  exit 0
fi
if [ "\${1:-}" = "-m" ] && [ "\${2:-}" = "PyInstaller" ]; then
  shift 2
  distpath=""
  while [ "\$#" -gt 0 ]; do
    case "\$1" in
      --distpath) distpath="\$2"; shift 2 ;;
      *) shift ;;
    esac
  done
  bundle="\$distpath/budian-harness-sidecar"
  mkdir -p "\$bundle/_internal"
  printf '#!/bin/sh\\nexit 0\\n' > "\$bundle/budian-harness-sidecar"
  chmod +x "\$bundle/budian-harness-sidecar"
  exit 0
fi
exit 1
`;

function makeFixture() {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), 'budian-sidecar-test-'));
  const caller = path.join(root, 'caller');
  const buildTmp = path.join(root, 'tmp');
  fs.mkdirSync(caller);
  fs.mkdirSync(buildTmp);
  const fakePython = path.join(root, 'fake-python.sh');
  fs.writeFileSync(fakePython, FAKE_PYTHON, { mode: 0o755 });
  const fakeBrowser = path.join(root, 'fake-browser');
  fs.writeFileSync(fakeBrowser, '#!/bin/sh\nexit 0\n', { mode: 0o755 });
  const log = path.join(root, 'venv.log');
  const env = {
    ...process.env,
    PYTHON: fakePython,
    TMPDIR: buildTmp,
    FAKE_BROWSER_TOOL: fakeBrowser,
    FAKE_LOG: log,
  };
  return { root, caller, buildTmp, env, log };
}

function runBuild(caller, env, outArg) {
  return new Promise((resolve) => {
    const child = spawn('bash', [scriptPath, outArg], { cwd: caller, env });
    let stdout = '';
    let stderr = '';
    child.stdout.on('data', (chunk) => { stdout += chunk; });
    child.stderr.on('data', (chunk) => { stderr += chunk; });
    child.on('close', (code) => resolve({ code, stdout, stderr }));
  });
}

{
  const fixture = makeFixture();
  try {
    const result = spawnSync('bash', [scriptPath, 'rel out'], {
      cwd: fixture.caller,
      env: fixture.env,
      encoding: 'utf8',
      timeout: 30000,
    });
    assert.equal(result.status, 0, `dry-run build failed:\n${result.stdout}\n${result.stderr}`);
    const output = path.join(fixture.caller, 'rel out', 'budian-harness-sidecar');
    assert.ok(fs.existsSync(path.join(output, 'budian-harness-sidecar')), 'relative output dir must receive sidecar');
    assert.ok(fs.existsSync(path.join(output, '_internal')), 'relative output dir must receive _internal');
    assert.deepEqual(fs.readdirSync(fixture.buildTmp), [], 'temp work dir must be removed after success');
    const workRuns = fs.readFileSync(fixture.log, 'utf8').trim().split('\n');
    assert.equal(workRuns.length, 1);
    assert.match(workRuns[0], /budian-sidecar-build\.[A-Za-z0-9]+[\\/]venv$/);
    assert.equal(fs.existsSync(path.dirname(workRuns[0])), false, 'private work dir must be cleaned');
  } finally {
    fs.rmSync(fixture.root, { recursive: true, force: true });
  }
}

// Failure path: the EXIT trap still cleans the private temp dir and leaves no output.
{
  const fixture = makeFixture();
  try {
    const failingPython = path.join(fixture.root, 'fail-python.sh');
    fs.writeFileSync(
      failingPython,
      `#!/usr/bin/env bash
if [ "\${1:-}" = "-c" ]; then exit 0; fi
if [ "\${1:-}" = "-m" ] && [ "\${2:-}" = "venv" ]; then
  printf '%s\\n' "\$3" >> "\${FAKE_LOG:-/dev/null}"
  mkdir -p "\$3/bin"
  cp "\$0" "\$3/bin/python"
  chmod +x "\$3/bin/python"
  exit 0
fi
exit 1
`,
      { mode: 0o755 },
    );
    const env = { ...fixture.env, PYTHON: failingPython };
    const result = spawnSync('bash', [scriptPath, 'failed-out'], {
      cwd: fixture.caller,
      env,
      encoding: 'utf8',
      timeout: 30000,
    });
    assert.notEqual(result.status, 0, 'failing dependency install must fail the build');
    assert.deepEqual(fs.readdirSync(fixture.buildTmp), [], 'temp work dir must be cleaned on failure');
    assert.equal(
      fs.existsSync(path.join(fixture.caller, 'failed-out', 'budian-harness-sidecar', 'budian-harness-sidecar')),
      false,
      'failed build must not publish a partial sidecar',
    );
  } finally {
    fs.rmSync(fixture.root, { recursive: true, force: true });
  }
}

// Parallel builds sharing TMPDIR must get distinct private work dirs and both succeed.
{
  const fixture = makeFixture();
  try {
    const [a, b] = await Promise.all([
      runBuild(fixture.caller, fixture.env, 'out-a'),
      runBuild(fixture.caller, fixture.env, 'out-b'),
    ]);
    assert.equal(a.code, 0, `parallel build A failed:\n${a.stdout}\n${a.stderr}`);
    assert.equal(b.code, 0, `parallel build B failed:\n${b.stdout}\n${b.stderr}`);
    for (const dir of ['out-a', 'out-b']) {
      assert.ok(
        fs.existsSync(path.join(fixture.caller, dir, 'budian-harness-sidecar', 'budian-harness-sidecar')),
        `${dir} must receive its sidecar`,
      );
    }
    const workDirs = fs.readFileSync(fixture.log, 'utf8').trim().split('\n').map((line) => path.dirname(line));
    assert.equal(workDirs.length, 2, 'each build should create its own venv');
    assert.notEqual(workDirs[0], workDirs[1], 'parallel builds must not share a fixed work dir');
    for (const dir of workDirs) assert.equal(fs.existsSync(dir), false, 'private work dirs must be cleaned');
    assert.deepEqual(fs.readdirSync(fixture.buildTmp), []);
  } finally {
    fs.rmSync(fixture.root, { recursive: true, force: true });
  }
}

// ---------- 3) E2E evidence defaults ----------
{
  const scripts = [
    'e2e-ui.mjs',
    'e2e-interactions.mjs',
    'e2e-features.mjs',
    'e2e-extra.mjs',
    'e2e-run-interrupted.mjs',
  ];
  const legacyEvidencePath = ['/root', 'workspace', 'audit', 'evidence'].join('/');
  for (const name of scripts) {
    const rel = `backend/scripts/${name}`;
    const source = read(rel);
    assert.ok(!source.includes(legacyEvidencePath), `${name} still hardcodes audit evidence path`);
    assert.match(
      source,
      /process\.env\.BUDIAN_E2E_EVIDENCE \|\| path\.join\((?:os\.tmpdir\(\)|tmpdir\(\)), 'budian-e2e-evidence'\)/,
      `${name} evidence default must be os.tmpdir()/budian-e2e-evidence`,
    );
    assert.match(source, /mkdirSync\((?:EVIDENCE|EVIDENCE_DIR), \{ recursive: true \}\)/, `${name} must create evidence dir`);
    const checked = spawnSync(process.execPath, ['--check', path.join(ROOT, rel)], { encoding: 'utf8' });
    assert.equal(checked.status, 0, `${name} syntax check failed: ${checked.stderr}`);
  }
  assert.ok(!read('backend/scripts/test-e2e.sh').includes(legacyEvidencePath));
}

console.log('audit desktop scripts contracts: PASS');
