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
    // Surface the backend's Chinese detail for 409/404 instead of the
    // library's opaque content-type error (error responses are JSON).
    async onopen(response) {
      if (!response.ok) {
        let detail = `请求失败 (${response.status})`;
        try {
          const body = (await response.json()) as { detail?: string };
          if (body?.detail) detail = body.detail;
        } catch {
          /* non-JSON error body: keep the generic message */
        }
        throw new Error(detail);
      }
      // Overriding onopen disables the library's default content-type check.
      const contentType = response.headers.get('content-type');
      if (!contentType?.startsWith('text/event-stream')) {
        throw new Error(`意外的响应类型: ${contentType}`);
      }
    },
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
      // onError 先于 onClose 触发：其重连守卫检查 streamConvId，而 onClose
      // （在 finish 内）会将其清空，顺序反了会让守卫永远失败。
      onError(err instanceof Error ? err.message : '连接中断');
      finish();
      throw err; // stop fetch-event-source's auto-retry; reattach is explicit
    },
  }).catch(() => {
    /* aborted or already reported via onerror */
  });
}