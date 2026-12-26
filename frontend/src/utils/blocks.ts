import type { Block, Message } from '../api/types';

/** Terminal run: close running cards, demote in-progress todos to pending
 *  and expire unanswered interrupt cards (their buttons would only 409). */
export function settleRunningBlocks(blocks: Block[], status: 'stopped' | 'error'): Block[] {
  return blocks.map((b) => {
    if (b.type === 'interrupt' && !b.resolved) {
      // stopped = the user ended the run; error = it died with the card pending.
      return {
        ...b,
        resolved: true,
        decision: status === 'stopped' ? 'cancelled' : 'expired',
      } as Block;
    }
    if ((b.type === 'tool' || b.type === 'subagent') && b.status === 'running') {
      return { ...b, status } as Block;
    }
    if (b.type === 'plan' && b.todos.some((t) => t.status === 'in_progress')) {
      return {
        ...b,
        todos: b.todos.map((t) =>
          t.status === 'in_progress' ? { ...t, status: 'pending' } : t,
        ),
      } as Block;
    }
    return b;
  });
}

/** Terminal messages loaded from the backend may still carry running blocks
 *  or pending interrupts when their run died without terminal events (e.g.
 *  backend restart): settle them against the message's own status. */
export function settleLoadedMessage(m: Message): Message {
  if (m.status !== 'error' && m.status !== 'stopped') return m;
  const blocks = m.blocks_json;
  if (!blocks) return m;
  return { ...m, blocks_json: settleRunningBlocks(blocks, m.status) };
}
