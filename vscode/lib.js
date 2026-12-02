'use strict';
// What the extension sends, without VS Code: pure helpers, tested with `npm test` (node --test test/lib.test.js).

const DEFAULT_HUB = 'http://127.0.0.1:8765';
const TOKEN_KEY = 'localchat.hubToken'; // in VS Code's secret storage, never in settings
const MAX_OUTPUT = 64 * 1024; // what is kept of a running command's output; the hub keeps far less
const LOCAL_HOSTS = new Set(['127.0.0.1', 'localhost', '[::1]']);

/** Only the hub on this computer: the token and the commands never go anywhere else. */
function isLocalHub(url) {
  try {
    const parsed = new URL(url);
    return parsed.protocol === 'http:' && LOCAL_HOSTS.has(parsed.hostname);
  } catch {
    return false;
  }
}

/**
 * A text cut by `slice` without half a character at its ends. JavaScript counts UTF-16 units - a smiley is two - and
 * a cut between them leaves a half the hub refuses as JSON: the report of a long output was lost.
 */
function whole(text) {
  let start = 0;
  let end = text.length;
  if (end > start && (text.charCodeAt(start) & 0xfc00) === 0xdc00) {
    start += 1; // the second half of a character whose first was cut off
  }
  if (end > start && (text.charCodeAt(end - 1) & 0xfc00) === 0xd800) {
    end -= 1; // the first half of one whose second was
  }
  return start === 0 && end === text.length ? text : text.slice(start, end);
}

/** A text the hub takes: half a character the terminal itself printed, anywhere in it, becomes U+FFFD. */
function sound(text) {
  return whole(text).replace(/\p{Cs}/gu, '\uFFFD');
}

/** The output so far plus a new piece, cut to its last `max` characters - whole ones. */
function keepTail(buffer, chunk, max = MAX_OUTPUT) {
  const joined = buffer + chunk;
  return joined.length > max ? whole(joined.slice(joined.length - max)) : joined;
}

/** {path, line} of the open file; null for anything that is not a file on disk (output panes, untitled). */
function focusPayload(uri, zeroBasedLine) {
  if (!uri || uri.scheme !== 'file' || !uri.fsPath) {
    return null;
  }
  return { path: uri.fsPath, line: Math.max(1, (zeroBasedLine || 0) + 1) };
}

/** A finished command as the hub takes it; null for an empty line (Enter alone). */
function commandPayload({ terminal, cwd, commandLine, exitCode, output, startedAt, endedAt }) {
  const command = String(commandLine || '').trim();
  if (!command) {
    return null;
  }
  return {
    terminal: sound(String(terminal || '').slice(0, 200)),
    cwd: sound(String(cwd || '')),
    command: sound(command.slice(0, 20000)),
    exit_code: Number.isInteger(exitCode) ? exitCode : null,
    output: sound(String(output || '').slice(-200000)),
    duration_s: startedAt && endedAt && endedAt >= startedAt ? (endedAt - startedAt) / 1000 : null,
  };
}

/** The first folder that is known: a Uri, a path, or nothing. VS Code does not always tell a command's folder. */
function pickCwd(...candidates) {
  for (const candidate of candidates) {
    const folder = candidate && (typeof candidate === 'string' ? candidate : candidate.fsPath);
    if (folder) {
      return folder;
    }
  }
  return '';
}

/** `fn` once things have been quiet for `ms`. */
function debounce(fn, ms) {
  let timer = null;
  return (...args) => {
    clearTimeout(timer);
    timer = setTimeout(() => fn(...args), ms);
  };
}

module.exports = {
  DEFAULT_HUB, TOKEN_KEY, MAX_OUTPUT, isLocalHub, whole, keepTail, focusPayload, commandPayload, pickCwd, debounce,
};
