import { create } from 'zustand';
import { api, tokens } from '../api/client';
import type { SystemSettings, TokenPair, User } from '../api/types';

interface AuthState {
  user: User | null;
  demoMode: boolean;
  ready: boolean;
  login: (username: string, password: string) => Promise<void>;
  register: (username: string, password: string, nickname: string) => Promise<void>;
  setUser: (user: User) => void;
  logout: () => void;
  bootstrap: () => Promise<void>;
}

export const useAuth = create<AuthState>((set) => ({
  user: null,
  // 演示模式标志，默认按演示态渲染，以 /settings/public 返回值为准。
  demoMode: true,
  ready: false,

  login: async (username, password) => {
    const pair = await api<TokenPair>('/auth/login', {
      method: 'POST',
      body: JSON.stringify({ username, password }),
    });
    tokens.set(pair.access_token, pair.refresh_token);
    set({ user: pair.user, ready: true });
    void refreshDemoMode();
  },

  register: async (username, password, nickname) => {
    const pair = await api<TokenPair>('/auth/register', {
      method: 'POST',
      body: JSON.stringify({ username, password, nickname }),
    });
    tokens.set(pair.access_token, pair.refresh_token);
    set({ user: pair.user, ready: true });
    void refreshDemoMode();
  },

  setUser: (user) => set({ user }),

  logout: () => {
    tokens.clear();
    set({ user: null });
  },

  bootstrap: async () => {
    void refreshDemoMode();
    if (!tokens.access) {
      set({ ready: true });
      return;
    }
    try {
      const user = await api<User>('/auth/me');
      set({ user, ready: true });
    } catch {
      tokens.clear();
      set({ user: null, ready: true });
    }
  },
}));

// 演示模式由服务端配置控制；拉取失败保持默认演示态，限制仍由后端兜底。
async function refreshDemoMode() {
  const s = await api<SystemSettings>('/settings/public').catch(() => null);
  if (s) useAuth.setState({ demoMode: s.demo_mode });
}