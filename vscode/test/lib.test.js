'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
const lib = require('../lib');

test('only the hub on this computer', () => {
  assert.equal(lib.isLocalHub('http://127.0.0.1:8765'), true);
  assert.equal(lib.isLocalHub('http://localhost:8765/'), true);
  assert.equal(lib.isLocalHub('http://[::1]:8765'), true);
  assert.equal(lib.isLocalHub('https://127.0.0.1:8765'), false);
  assert.equal(lib.isLocalHub('http://192.168.0.5:8765'), false);
  assert.equal(lib.isLocalHub('http://127.0.0.1.evil.example:8765'), false);
  assert.equal(lib.isLocalHub('not a url'), false);
});

test('the output keeps its end', () => {
  assert.equal(lib.keepTail('abc', 'def', 4), 'cdef');
  assert.equal(lib.keepTail('', 'xy'), 'xy');
});

test('the open file', () => {
  assert.deepEqual(lib.focusPayload({ scheme: 'file', fsPath: 'D:\\p\\a.py' }, 41), { path: 'D:\\p\\a.py', line: 42 });
  assert.equal(lib.focusPayload({ scheme: 'untitled', fsPath: '' }, 0), null);
  assert.equal(lib.focusPayload(undefined, 0), null);
});

test('a finished command', () => {
  const body = lib.commandPayload({
    terminal: 'pwsh', cwd: 'D:\\p', commandLine: '  pytest -q ', exitCode: 1, output: 'E  1 failed', startedAt: 1000,
    endedAt: 3500,
  });
  assert.deepEqual(body, { terminal: 'pwsh', cwd: 'D:\\p', command: 'pytest -q', exit_code: 1, output: 'E  1 failed',
    duration_s: 2.5 });
  assert.equal(lib.commandPayload({ commandLine: '   ' }), null);
  assert.equal(lib.commandPayload({ commandLine: 'ls', exitCode: undefined }).exit_code, null);
});

test('debounce waits for quiet', async () => {
  let calls = 0;
  const later = lib.debounce(() => { calls += 1; }, 20);
  later(); later(); later();
  await new Promise((resolve) => setTimeout(resolve, 60));
  assert.equal(calls, 1);
});

test('a cut never leaves half a character', () => {
  // a smiley is two UTF-16 units: a cut between them left half of it, and the hub refuses such JSON - the report of
  // a command with a long output was lost
  const smile = '\u{1F600}';
  assert.equal(lib.keepTail('', 'a' + smile + 'bc', 3), 'bc');
  assert.equal(lib.keepTail('', smile + 'bc', 4), smile + 'bc');
  const body = lib.commandPayload({
    terminal: 'x'.repeat(199) + smile, cwd: 'D:\\p', commandLine: 'echo ' + 'y'.repeat(19994) + smile, exitCode: 0,
    output: smile + 'z'.repeat(199999),
  });
  assert.equal(body.terminal, 'x'.repeat(199));
  assert.equal(body.command, 'echo ' + 'y'.repeat(19994));
  assert.equal(body.output, 'z'.repeat(199999));
  // half a character the terminal itself printed, in the middle: a mark in its place
  const broken = lib.commandPayload({ commandLine: 'ls', cwd: 'D:\\p\uD83D', output: 'a\uD83Db' + smile });
  assert.equal(broken.output, 'a\uFFFDb' + smile);
  assert.equal(broken.cwd, 'D:\\p'); // at an end: it goes
  assert.equal(lib.whole('\uDE00ab\uD83D'), 'ab');
  assert.equal(lib.whole(smile), smile);
});

test('the folder of a command', () => {
  assert.equal(lib.pickCwd(undefined, null, 'D:/p', { fsPath: 'D:/q' }), 'D:/p');
  assert.equal(lib.pickCwd(undefined, { fsPath: 'D:/q' }), 'D:/q');
  assert.equal(lib.pickCwd(undefined, { fsPath: '' }), '');
});
