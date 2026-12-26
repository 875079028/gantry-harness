// One live SSE stream against a conversation's run, plus the text-delta
// buffer that keeps streaming renders cheap.

import type { Block, SSEEnvelope } from '../api/types';
import { openStream } from '../api/sse';
import type { ChatState } from './chat';

type SetState = (fn: (s: ChatState) => Partial<ChatState>) => void;

// Streaming text deltas are applied at most every 100ms: a per-token set()
// re-renders the whole live message (Markdown re-parse is O(text length)),
// which janks the entire page on long answers. Structural events flush the
// buffer first so block ordering is preserved.
const TEXT_FLUSH_MS = 100;

export interface AttachOptions {
  convId: number;
  url: string;
  method: 'GET' | 'POST';
  body?: unknown;
  /** Same-run reattach (resume / reconnect): keep lastSeq so the replayed
   *  event buffer skips events this stream already applied. */
  keepSeq: boolean;
  onEvent: (ev: SSEEnvelope) => void;
  onError: (message: string) => void;
}

export class StreamSession {
  /** Conversation whose stream is live; null when idle. */
  convId: number | null = null;
  private controller: AbortController | null = null;
  // Highest event seq applied by the current stream. Every (re)subscribe
  // replays the run's FULL event buffer; comparing against this lets resume /
  // reattach skip already-applied events instead of resetting the message
  // (the reset collapses its height and makes the chat page re-scroll).
  private lastSeq = 0;
  private pendingText = new Map<string, { type: 'reasoning' | 'text'; text: string }>();
  private flushTimer: number | null = null;

  constructor(private readonly set: SetState) {}

  isCurrent(convId: number): boolean {
    return this.convId === convId;
  }

  /** True when the event is new for this stream; advances the seq. */
  acceptSeq(ev: SSEEnvelope): boolean {
    if (ev.seq <= this.lastSeq) return false;
    this.lastSeq = ev.seq;
    return true;
  }

  bufferDelta(blockId: string, type: 'reasoning' | 'text', text: string): void {
    const prev = this.pendingText.get(blockId);
    if (prev) prev.text += text;
    else this.pendingText.set(blockId, { type, text });
    if (this.flushTimer === null) {
      this.flushTimer = window.setTimeout(() => {
        this.flushTimer = null;
        this.flush();
      }, TEXT_FLUSH_MS);
    }
  }

  /** Append all buffered delta text to the last assistant message in one set(). */
  flush(): void {
    if (this.flushTimer !== null) {
      window.clearTimeout(this.flushTimer);
      this.flushTimer = null;
    }
    if (this.pendingText.size === 0) return;
    const entries = [...this.pendingText.entries()];
    this.pendingText.clear();
    this.set((s) => {
      const messages = [...s.messages];
      for (let i = messages.length - 1; i >= 0; i--) {
        if (messages[i].role !== 'assistant') continue;
        let blocks = messages[i].blocks_json ?? [];
        for (const [blockId, { type, text }] of entries) {
          const idx = blocks.findIndex((b) => b.id === blockId);
          if (idx >= 0) {
            const block = blocks[idx];
            if (block.type === 'reasoning' || block.type === 'text') {
              blocks = [...blocks];
              blocks[idx] = { ...block, text: block.text + text };
            }
          } else {
            blocks = [...blocks, { id: blockId, type, text } as Block];
          }
        }
        messages[i] = { ...messages[i], blocks_json: blocks };
        break;
      }
      return { messages };
    });
  }

  /** Abort the stream and drop any buffered text (it belongs to the outgoing
   *  stream's message and must not leak into the next one). */
  close(): void {
    this.controller?.abort();
    this.controller = null;
    this.convId = null;
    this.discardBuffer();
  }

  attach(opts: AttachOptions): void {
    const { convId, keepSeq } = opts;
    // Same-conversation reattach keeps the streamed message: buffered deltas
    // already advanced lastSeq, so flush them instead of discarding.
    if (keepSeq && this.convId === convId) this.flush();
    this.close();
    this.controller = new AbortController();
    this.convId = convId;
    if (!keepSeq) this.lastSeq = 0;
    openStream({
      url: opts.url,
      method: opts.method,
      body: opts.body,
      signal: this.controller.signal,
      onEvent: opts.onEvent,
      onError: opts.onError,
      onClose: () => {
        if (this.convId === convId) this.convId = null;
      },
    });
  }

  private discardBuffer(): void {
    if (this.flushTimer !== null) {
      window.clearTimeout(this.flushTimer);
      this.flushTimer = null;
    }
    this.pendingText.clear();
  }
}
