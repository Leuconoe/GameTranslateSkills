#!/usr/bin/env node
// Move one title folder between zones (_working/_complete/_waitng/_hold/_archive) and update its registry row.
// Usage: node scripts/title-move.mjs --titles-root <dir> --tid <base TID> --to <_zone> [--status "<status>"] [--dry-run]
// Refuses: reparse points (junction/symlink) anywhere in the tree, an existing destination, a cross-volume move,
// a status the target zone does not allow. Same-volume rename only (no copy, no links). Registry written LF, then
// registry:check runs; a failed registry write renames the folder back. EPERM/EBUSY/EACCES on the rename prints what
// usually holds the folder (Explorer/terminal cwd inside the title) and file lockers via Windows Restart Manager.
import { spawnSync } from 'node:child_process';
import fs from 'node:fs';
import path from 'node:path';
import { pathToFileURL } from 'node:url';
import { checkRegistry, registryFile, stateOf, ZONES } from './check-game-registry.mjs';
import { flag, option, parseArgs, requiredOption } from './lib/args.mjs';

export function reparsePoints(dir, limit = 20) {
  const found = [];
  const stack = [dir];
  while (stack.length && found.length < limit) {
    const d = stack.pop();
    if (fs.lstatSync(d).isSymbolicLink()) { found.push(d); continue; } // Node reports junctions as symlinks
    for (const e of fs.readdirSync(d, { withFileTypes: true })) {
      const p = path.join(d, e.name);
      if (e.isSymbolicLink()) found.push(p);
      else if (e.isDirectory()) stack.push(p);
    }
  }
  return found;
}

// Windows Restart Manager: processes holding any of these FILES open. Directory handles (a shell/Explorer/agent cwd)
// are not reported by Restart Manager. Returns null when unavailable (non-Windows, PowerShell/Add-Type failure).
const RM_PS = String.raw`[Console]::OutputEncoding = [Text.Encoding]::UTF8
$files = [Text.Encoding]::UTF8.GetString([Convert]::FromBase64String([Console]::In.ReadToEnd().Trim())) -split [char]10
Add-Type -TypeDefinition @'
using System; using System.Text; using System.Collections.Generic; using System.Runtime.InteropServices;
public static class RmWho {
  [StructLayout(LayoutKind.Sequential)] public struct UP { public int pid; public uint lo, hi; }
  [StructLayout(LayoutKind.Sequential, CharSet = CharSet.Unicode)] public struct INFO { public UP p;
    [MarshalAs(UnmanagedType.ByValTStr, SizeConst = 256)] public string app;
    [MarshalAs(UnmanagedType.ByValTStr, SizeConst = 64)] public string svc; public int type; public uint status; public uint session;
    [MarshalAs(UnmanagedType.Bool)] public bool restartable; }
  [DllImport("rstrtmgr.dll", CharSet = CharSet.Unicode)] static extern int RmStartSession(out uint h, int f, StringBuilder key);
  [DllImport("rstrtmgr.dll")] static extern int RmEndSession(uint h);
  [DllImport("rstrtmgr.dll", CharSet = CharSet.Unicode)] static extern int RmRegisterResources(uint h, uint nf, string[] f, uint na, UP[] a, uint ns, string[] s);
  [DllImport("rstrtmgr.dll")] static extern int RmGetList(uint h, out uint need, ref uint n, [In, Out] INFO[] info, ref uint reasons);
  public static List<string> Who(string[] files) {
    var res = new List<string>(); uint h;
    if (RmStartSession(out h, 0, new StringBuilder(64)) != 0) return res;
    try {
      if (RmRegisterResources(h, (uint)files.Length, files, 0, null, 0, null) != 0) return res;
      uint need = 0, n = 0, r = 0;
      if (RmGetList(h, out need, ref n, null, ref r) == 234 && need > 0) {
        var info = new INFO[need]; n = need;
        if (RmGetList(h, out need, ref n, info, ref r) == 0) for (int i = 0; i < n; i++) res.Add(info[i].p.pid + "\t" + info[i].app);
      }
    } finally { RmEndSession(h); }
    return res;
  }
}
'@
[RmWho]::Who([string[]]$files) | ForEach-Object { $_ }`;

export function lockingProcesses(files) {
  if (process.platform !== 'win32' || !files.length) return null;
  const r = spawnSync('powershell.exe', ['-NoProfile', '-NonInteractive', '-EncodedCommand', Buffer.from(RM_PS, 'utf16le').toString('base64')],
    { input: Buffer.from(files.join('\n'), 'utf8').toString('base64'), encoding: 'utf8', timeout: 60000 });
  if (r.status !== 0) return null;
  return r.stdout.split(/\r?\n/).filter(Boolean).map((l) => { const [pid, ...app] = l.split('\t'); return { pid: Number(pid), app: app.join('\t') }; });
}

function someFiles(dir, limit = 2000) {
  const out = [];
  const stack = [dir];
  while (stack.length && out.length < limit) {
    const d = stack.pop();
    for (const e of fs.readdirSync(d, { withFileTypes: true })) {
      const p = path.join(d, e.name);
      if (e.isDirectory()) stack.push(p);
      else if (e.isFile() && out.length < limit) out.push(p);
    }
  }
  return out;
}

// EPERM/EBUSY/EACCES on the folder rename: say what usually holds it and list file lockers when Restart Manager can.
export function lockHint(src, error, lockers = undefined) {
  const inside = (p) => { const r = path.relative(path.resolve(src), path.resolve(p)); return r === '' || (!r.startsWith('..') && !path.isAbsolute(r)); };
  const lines = [`${error.code} renaming ${src}: something holds the folder or a file in it.`,
    '- Close Explorer windows and terminals/shells whose current directory is inside the title.',
    '- The agent/session cwd must not be inside the title: do not cd into a title before moving it.'];
  if (inside(process.cwd())) lines.push(`- THIS process cwd is inside the title: ${process.cwd()}`);
  if (lockers === undefined) lockers = lockingProcesses(someFiles(src));
  if (lockers === null) lines.push('- Restart Manager unavailable: file lockers not listed.');
  else if (lockers.length) lines.push('- Processes holding files (Restart Manager):', ...lockers.map((l) => `    pid ${l.pid} ${l.app}`));
  else lines.push('- Restart Manager: no process holds a file (first 2000 files checked).');
  lines.push('- Directory handles (a cwd, an open Explorer folder) cannot be listed by Restart Manager; check those by hand.');
  return lines.join('\n');
}

export function moveTitle({ root, tid, to, status, dryRun = false }) {
  if (!(to in ZONES)) throw new Error(`--to must be one of ${Object.keys(ZONES).join(', ')}`);
  const regFile = registryFile(root);
  const raw = fs.readFileSync(regFile, 'utf8');
  const bom = raw.startsWith('﻿');
  const lines = raw.replace(/^﻿/, '').split(/\r?\n/);
  while (lines.at(-1) === '') lines.pop();
  const header = lines[0].split('\t');
  const col = (c) => header.indexOf(c);
  const i = lines.findIndex((l, n) => n > 0 && (l.split('\t')[col('base_title_id')] ?? '').toUpperCase() === tid.toUpperCase());
  if (i < 0) throw new Error(`${tid} not in registry`);
  const cells = lines[i].split('\t');
  const rel = cells[col('release_folder')].replace(/\\/g, '/');
  const src = path.join(root, rel);
  const dst = path.join(root, to, path.basename(rel));
  const newStatus = status ?? cells[col('status')];
  const allowed = ZONES[to];
  if (allowed && !allowed.includes(stateOf(newStatus))) throw new Error(`${to} expects status ${allowed.join('|')}; pass --status`);
  if (!allowed && ['complete', 'removed'].includes(stateOf(newStatus))) throw new Error(`${to} cannot hold status '${stateOf(newStatus)}'; pass --status`);
  if (!fs.existsSync(src) || !fs.statSync(src).isDirectory()) throw new Error(`source folder missing: ${src}`);
  if (fs.existsSync(dst)) throw new Error(`destination exists: ${dst}`);
  if (path.parse(path.resolve(src)).root.toLowerCase() !== path.parse(path.resolve(dst)).root.toLowerCase()) throw new Error('cross-volume move refused');
  const links = reparsePoints(src);
  if (links.length) throw new Error(`reparse points inside (protected; resolve first):\n  ${links.join('\n  ')}`);
  cells[col('release_folder')] = `${to}/${path.basename(rel)}`;
  cells[col('status')] = newStatus;
  lines[i] = cells.join('\t');
  const plan = `${rel} -> ${cells[col('release_folder')]} | status: ${newStatus}`;
  if (dryRun) return { plan, errors: [] };
  fs.mkdirSync(path.dirname(dst), { recursive: true });
  try {
    fs.renameSync(src, dst);
  } catch (error) {
    if (['EPERM', 'EBUSY', 'EACCES'].includes(error.code)) throw new Error(lockHint(src, error));
    throw error;
  }
  try {
    const tmp = `${regFile}.tmp`;
    fs.writeFileSync(tmp, (bom ? '﻿' : '') + lines.join('\n') + '\n');
    fs.renameSync(tmp, regFile);
  } catch (error) {
    fs.renameSync(dst, src);
    throw error;
  }
  return { plan, errors: checkRegistry(root).errors };
}

if (import.meta.url === pathToFileURL(process.argv[1]).href) {
  const args = parseArgs(process.argv.slice(2));
  try {
    const r = moveTitle({
      root: path.resolve(option(args, 'titles-root') ?? process.env.GT_TITLES_ROOT ?? requiredOption(args, 'titles-root')),
      tid: requiredOption(args, 'tid'),
      to: requiredOption(args, 'to'),
      status: option(args, 'status'),
      dryRun: flag(args, 'dry-run'),
    });
    console.log(`${flag(args, 'dry-run') ? 'DRY ' : ''}moved ${r.plan}`);
    for (const e of r.errors) console.log(`ERROR ${e}`);
    console.log(`registry:check ${r.errors.length} error(s)`);
    process.exit(r.errors.length ? 1 : 0);
  } catch (error) {
    console.error(`REFUSED ${error.message}`);
    process.exit(2);
  }
}
