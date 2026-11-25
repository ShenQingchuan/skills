#!/usr/bin/env node
// 通过标准 ACP（Agent Client Protocol，stdio JSON-RPC）向 agy 发一轮 prompt，把 agent 回复文本写到文件。
// 用法：node acp_prompt.mjs --prompt-file p.md --out out.md [--session ID --cwd DIR] [--model gemini-4-hydrogen] [--effort high] [--allow-tools] [--timeout 900]
// 每次调用结束会在 stderr 打印 sessionId 和 cwd；下次带上 --session 和 --cwd 就是接着同一个会话聊。
import { spawn } from 'node:child_process';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';

const args = Object.fromEntries(process.argv.slice(2).reduce((a, v, i, arr) => (v.startsWith('--') && a.push([v.slice(2), arr[i + 1]?.startsWith('--') || arr[i + 1] === undefined ? 'true' : arr[i + 1]]), a), []));
if (!args['prompt-file'] || !args.out) { console.error('need --prompt-file and --out'); process.exit(2); }
// 默认在新建的空目录里跑：没指定 --cwd 时，agy 看不到任何项目文件
const cwd = path.resolve(args.cwd || fs.mkdtempSync(path.join(os.tmpdir(), 'agy-acp-')));
const timeoutMs = Number(args.timeout || 900) * 1000;

const agent = spawn('agy', ['acp', '--disable-telemetry'], { cwd, stdio: ['pipe', 'pipe', 'pipe'] });
const errLog = args.out + '.stderr.log';
agent.stderr.on('data', d => fs.appendFileSync(errLog, d));
agent.on('exit', code => { if (!done) { console.error(`agy exited early (${code}), see ${errLog}`); process.exit(1); } });

let buf = '', nextId = 1, text = '', done = false, collecting = false;
const pending = new Map(), events = new Set();
const send = m => agent.stdin.write(JSON.stringify(m) + '\n');
const call = (method, params) => { const id = nextId++; send({ jsonrpc: '2.0', id, method, params }); return new Promise((res, rej) => pending.set(id, { res, rej })); };

agent.stdout.on('data', d => {
  buf += d; let i;
  while ((i = buf.indexOf('\n')) >= 0) {
    const line = buf.slice(0, i).trim(); buf = buf.slice(i + 1);
    if (!line) continue;
    let m; try { m = JSON.parse(line); } catch { continue; }
    if (m.id != null && !m.method) { const p = pending.get(m.id); pending.delete(m.id); m.error ? p?.rej(m.error) : p?.res(m.result); continue; }
    if (m.method === 'session/update') {
      const u = m.params.update;
      // 恢复旧会话时 agy 可能先回放历史消息，只收本轮发出任务之后的回答
      if (u.sessionUpdate === 'agent_message_chunk' && u.content?.type === 'text') { if (collecting) text += u.content.text; }
      else events.add(u.sessionUpdate);
      continue;
    }
    if (m.method === 'session/request_permission') {
      // 默认拒绝 agy 改文件、跑命令；显式传 --allow-tools 才放行（每次只允许这一次）
      const want = args['allow-tools'] ? 'allow_once' : 'reject';
      const opt = (m.params.options || []).find(o => String(o.kind).startsWith(want));
      send({ jsonrpc: '2.0', id: m.id, result: { outcome: opt ? { outcome: 'selected', optionId: opt.optionId } : { outcome: 'cancelled' } } });
      events.add(args['allow-tools'] ? 'permission_allowed' : 'permission_rejected');
      continue;
    }
    if (m.id != null) send({ jsonrpc: '2.0', id: m.id, error: { code: -32601, message: `client does not support ${m.method}` } });
  }
});

const timer = setTimeout(() => { console.error('timeout'); fs.writeFileSync(args.out, text); agent.kill(); process.exit(124); }, timeoutMs);
try {
  await call('initialize', { protocolVersion: 1, clientCapabilities: { fs: { readTextFile: false, writeTextFile: false }, terminal: false }, clientInfo: { name: 'use-agy-acp', version: '0.1.0' } });
  let sessionId = args.session;
  if (sessionId) {
    if (!args.cwd) throw { message: '--session 需要同时传当初的 --cwd' };
    // 优先 resume（不回放历史），agy 不支持时退回 load
    try { await call('session/resume', { sessionId, cwd, mcpServers: [] }); }
    catch { await call('session/load', { sessionId, cwd, mcpServers: [] }); }
  } else {
    sessionId = (await call('session/new', { cwd, mcpServers: [] })).sessionId;
  }
  for (const [configId, value] of [['model', args.model || 'gemini-4-hydrogen'], ['thought_level', args.effort]]) {
    if (value) await call('session/set_config_option', { sessionId, configId, value });
  }
  collecting = true;
  const r = await call('session/prompt', { sessionId, prompt: [{ type: 'text', text: fs.readFileSync(args['prompt-file'], 'utf8') }] });
  done = true; clearTimeout(timer);
  fs.writeFileSync(args.out, text);
  console.error(JSON.stringify({ stopReason: r.stopReason, chars: text.length, sessionId, cwd, events: [...events] }));
  agent.kill(); process.exit(r.stopReason === 'end_turn' ? 0 : 3);
} catch (e) {
  console.error('ACP error', JSON.stringify(e)); fs.writeFileSync(args.out, text); agent.kill(); process.exit(1);
}
