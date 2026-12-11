// Claude Code hook handler → appends dashboard events to events.jsonl.
// Wire it for PreToolUse (matcher "Agent"), SubagentStop, PostToolUse and Stop:
//   "command": "node dashboard/hook.js"
// Token counts come from the transcript's message.usage fields when they are there (best effort).
const fs = require('fs'), path = require('path');
const OUT = path.join(__dirname, 'events.jsonl');

let raw = '';
process.stdin.on('data', d => (raw += d));
process.stdin.on('end', () => {
  let h; try { h = JSON.parse(raw); } catch { return; }
  const emit = e => fs.appendFileSync(OUT, JSON.stringify({ ts: Date.now(), ...e }) + '\n');
  const modelOf = m => (/opus/i.test(m || '') ? 'opus' : /haiku/i.test(m || '') ? 'haiku' : 'sonnet');

  const usageFrom = file => {
    const u = { in: 0, out: 0, cache_read: 0 };
    try {
      for (const line of fs.readFileSync(file, 'utf8').split('\n')) {
        if (!line) continue;
        const x = JSON.parse(line).message?.usage; if (!x) continue;
        u.in += (x.input_tokens || 0) + (x.cache_creation_input_tokens || 0);
        u.out += x.output_tokens || 0;
        u.cache_read += x.cache_read_input_tokens || 0;
      }
    } catch {}
    return u;
  };

  switch (h.hook_event_name) {
    case 'PreToolUse':
      if (['Agent', 'Task'].includes(h.tool_name)) {
        const t = h.tool_input || {};
        const agent = t.subagent_type || 'worker';
        emit({ type: 'spawn', agent, role: agent, model: modelOf(t.model), task: t.description || (t.prompt || '').slice(0, 120) });
      } else {
        emit({ type: 'status', agent: 'lead', role: 'Lead Architect', model: 'opus', state: 'working', task: `${h.tool_name}` });
      }
      break;
    case 'SubagentStop': {
      const agent = h.agent_type || h.subagent_type || 'worker';
      const tp = h.agent_transcript_path || h.transcript_path;
      if (tp) emit({ type: 'tokens', agent, ...usageFrom(tp) });
      emit({ type: 'done', agent });
      break;
    }
    case 'Stop': {
      if (h.transcript_path) {
        // send a delta: remember what the lead has already reported
        const mark = path.join(__dirname, '.lead_usage.json');
        const now = usageFrom(h.transcript_path);
        let prev = { in: 0, out: 0, cache_read: 0 }; try { prev = JSON.parse(fs.readFileSync(mark)); } catch {}
        fs.writeFileSync(mark, JSON.stringify(now));
        emit({ type: 'tokens', agent: 'lead', model: 'opus', in: Math.max(0, now.in - prev.in), out: Math.max(0, now.out - prev.out), cache_read: Math.max(0, now.cache_read - prev.cache_read) });
      }
      emit({ type: 'status', agent: 'lead', model: 'opus', state: 'idle', task: 'Turn finished' });
      break;
    }
  }
});
