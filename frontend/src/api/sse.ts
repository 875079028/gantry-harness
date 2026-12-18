// SSE helpers built on fetch-event-source (supports Authorization headers).

import { fetchEventSource } from '@microsoft/fetch-event-source';
import { tokens } from './client';
import type { SSEEnvelope } from './types';

export interface StreamOptions {
  url: string;
  method?: 'GET' | 'POST';
  body?: unknown;
  signal: AbortSignal;
  onEvent: (event: SSEEnvelope) => void;
  onError: (message: string) => void;
  onClose: () => void;
}

export function openStream(opts: StreamOptions): void {
  const { url, method = 'GET', body, signal, onEvent, onError, onClose } = opts;
  let closed = false;
  const finish = () => {
    if (!closed) {
      closed = true;
      onClose();
    }
  };

  fetchEventSource(`/api${url}`, {
    method,
    signal,
    openWhenHidden: true,
    headers: {
      ...(body ? { 'Content-Type': 'application/json' } : {}),
      ...(tokens.access ? { Authorization: `Bearer ${tokens.access}` } : {}),
    },
    body: body ? JSON.stringify(body) : undefined,
    onmessage(msg) {
      if (!msg.data) return;
      try {
        onEvent(JSON.parse(msg.data) as SSEEnvelope);
      } catch {
        // ignore malformed frames (e.g. proxy artifacts)
      }
    },
    onclose() {
      finish();
    },
    onerror(err) {
      finish();
      onError(err instanceof Error ? err.message : '连接中断');
      throw err; // stop fetch-event-source's auto-retry; reattach is explicit
    },
  }).catch(() => {
    /* aborted or already reported via onerror */
  });
}