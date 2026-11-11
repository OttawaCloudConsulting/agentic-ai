#!/usr/bin/env node
// PreToolUse hook (matcher: Bash) — commit and PR text discipline.
//   1. Deny `git commit` commands that use heredocs or multi-line -m arguments, the root
//      cause of the recurring commit failures. Redirects to: git commit -F <file> (or `gcommit`).
//   2. Optional (.claude/toolkit.config.json -> commitHook.blockAuthorship: true, default off):
//      deny a commit message or PR text that carries a Claude authorship line
//      (Co-Authored-By: ... Claude, "Generated with Claude Code"). Inspected: the command text
//      itself (so -m, heredoc and herestring bodies, -F - with inline text, gh -f body=...),
//      files named by -F / --file / --body-file, gh api -F body=@file and --input, and a file
//      passed to gcommit as its argument. Files are read under every candidate directory:
//      the payload cwd, each literal `cd` target and each `-C` target in the command.
//      Not inspected: editor-composed messages and `--template` files. Complement this with
//      the `attribution` / `includeCoAuthoredBy` settings, which stop the harness adding them.
//
// Install in .claude/settings.json (project-relative, matches the checked-in config):
//   "hooks": { "PreToolUse": [ { "matcher": "Bash", "hooks": [
//     { "type": "command", "command": "node \"$CLAUDE_PROJECT_DIR/.claude/hooks/block-heredoc-commit.js\"", "timeout": 5 }
//   ] } ] }

const fs = require('fs');
const path = require('path');

const AUTHORSHIP = /co-authored-by:[^\n]*\bclaude\b|generated with \[?claude code/i;

function deny(reason) {
  console.log(
    JSON.stringify({
      hookSpecificOutput: {
        hookEventName: 'PreToolUse',
        permissionDecision: 'deny',
        permissionDecisionReason: reason,
      },
    })
  );
  process.exit(0);
}

function authorshipEnabled() {
  const root = process.env.CLAUDE_PROJECT_DIR || path.resolve(__dirname, '..', '..');
  try {
    const cfg = JSON.parse(fs.readFileSync(path.join(root, '.claude', 'toolkit.config.json'), 'utf8'));
    return !!(cfg && cfg.commitHook && cfg.commitHook.blockAuthorship === true);
  } catch {
    return false;
  }
}

// Quote-aware split into words; shell operators become their own tokens.
function tokenize(cmd) {
  const out = [];
  let cur = '';
  let has = false;
  let q = null;
  for (let i = 0; i < cmd.length; i++) {
    const c = cmd[i];
    if (q) {
      if (c === q) q = null;
      else if (c === '\\' && q === '"' && i + 1 < cmd.length) cur += cmd[++i];
      else cur += c;
      continue;
    }
    if (c === "'" || c === '"') { q = c; has = true; continue; }
    if (c === '\\' && i + 1 < cmd.length) { cur += cmd[++i]; has = true; continue; }
    if (/\s/.test(c) || ';&|()<>'.includes(c)) {
      if (has) { out.push(cur); cur = ''; has = false; }
      if (!/\s/.test(c)) out.push(c);
      continue;
    }
    cur += c;
    has = true;
  }
  if (has) out.push(cur);
  return out;
}

const OPS = new Set([';', '&', '|', '(', ')', '<', '>']);
const fieldFile = (v) => { const m = /^\w+=@(.+)$/.exec(v); return m ? m[1] : null; };

function candidateDirs(tokens, cwd) {
  const dirs = [cwd];
  for (let i = 0; i < tokens.length - 1; i++) {
    const t = tokens[i];
    if (!['cd', 'pushd', '-C'].includes(t)) continue;
    const d = tokens[i + 1];
    if (!d || OPS.has(d) || d.includes('$') || d === '-' || (t !== '-C' && d.startsWith('-'))) continue;
    for (const base of [...dirs]) {
      const r = path.resolve(base, d);
      if (!dirs.includes(r)) dirs.push(r);
    }
  }
  return dirs;
}

function messageFiles(tokens) {
  const files = [];
  const add = (v) => { if (v && v !== '-' && !v.includes('$')) files.push(v); };
  for (let i = 0; i < tokens.length; i++) {
    const t = tokens[i];
    const next = tokens[i + 1];
    if (['-F', '--file', '--body-file', '--input', '--field'].includes(t) || /^-[A-Za-z]+F$/.test(t)) {
      if (next && !OPS.has(next)) {
        const f = fieldFile(next);
        if (f) add(f);
        else if (!(t === '-F' || t === '--field') || !/^\w+=/.test(next)) add(next);
        i++;
      }
      continue;
    }
    let m;
    if ((m = /^--(?:file|body-file|input)=(.+)$/.exec(t))) { add(m[1]); continue; }
    if ((m = /^--field=(.+)$/.exec(t))) { add(fieldFile(m[1])); continue; }
    // -Fmsg, and a short-option cluster with an attached value: -aFmsg
    if ((m = /^-[A-Za-z]*?F(.+)$/.exec(t))) { add(fieldFile(m[1]) || (/^\w+=/.test(m[1]) ? null : m[1])); continue; }
    if (path.basename(t) === 'gcommit') {
      // every non-option argument of gcommit may be a message file
      for (let j = i + 1; j < tokens.length && !OPS.has(tokens[j]); j++) {
        if (!tokens[j].startsWith('-')) add(tokens[j]);
      }
    }
  }
  return files;
}

function carriesAuthorship(cmd, cwd) {
  if (AUTHORSHIP.test(cmd)) return true;
  // A quoted token holding whitespace may itself be a command (bash -c '...', sh -c "..."):
  // re-tokenise it and inspect it as well, depth-limited.
  const tokens = [];
  const expand = (text, depth) => {
    for (const t of tokenize(text)) {
      tokens.push(t);
      if (depth < 3 && /\s/.test(t)) {
        tokens.push(';');
        expand(t, depth + 1);
      }
    }
  };
  expand(cmd, 0);
  const dirs = candidateDirs(tokens, cwd);
  for (const file of messageFiles(tokens)) {
    for (const dir of dirs) {
      try {
        if (AUTHORSHIP.test(fs.readFileSync(path.resolve(dir, file), 'utf8'))) return true;
      } catch {
        // not a readable file here (a subject line, or another directory) — try the next
      }
    }
  }
  return false;
}

let input = '';
process.stdin.on('data', (d) => (input += d));
process.stdin.on('end', () => {
  let cmd = '';
  let cwd = process.cwd();
  try {
    const payload = JSON.parse(input);
    cmd = (payload.tool_input && payload.tool_input.command) || '';
    if (typeof cmd !== 'string') cmd = '';
    if (typeof payload.cwd === 'string' && payload.cwd) cwd = payload.cwd;
  } catch {
    process.exit(0); // unparseable — do not block
  }

  const isCommit = /git\s+([^\n;|&]*\s)?commit/.test(cmd);
  const isPrText = /\bgh\s+(pr\s+(create|edit|comment|review)|issue\s+(create|edit|comment)|api)\b/.test(cmd);
  const isGcommit = /\bgcommit\b/.test(cmd);
  if (!isCommit && !isPrText && !isGcommit) process.exit(0);

  if (authorshipEnabled() && carriesAuthorship(cmd, cwd)) {
    deny(
      'Claude authorship lines (Co-Authored-By: Claude, "Generated with Claude Code") are not ' +
        'allowed in commit messages or PR text in this project (commitHook.blockAuthorship). ' +
        'Remove the line and retry.'
    );
  }
  if (!isCommit) process.exit(0);

  // Covers `<<EOF`, `<<-EOF`, `<< EOF`, `<<'EOF'`, `<<"EOF"`, `<<\EOF` and
  // digit-leading delimiters like `<<1EOF`. Excludes `<<<` (herestring) and
  // bare-numeric `<< 2` (left-shift) so arithmetic in a commit command is not
  // mistaken for a heredoc.
  const usesHeredoc = /(?<!<)<<(?!<)-?\s*\\?['"]?(?:[A-Za-z_]|[0-9]+[A-Za-z_])/.test(cmd);
  const multilineDashM = /(^|\s)-m\b/.test(cmd) && cmd.includes('\n');

  if (usesHeredoc || multilineDashM) {
    deny(
      'Heredoc / multi-line -m commit messages break quoting (recurring failure). ' +
        'Write the message to a file and run: git commit -F <file> ' +
        '(or use the gcommit helper).'
    );
  }
  process.exit(0);
});
