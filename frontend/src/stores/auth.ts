import { create } from 'zustand';
import { api, tokens } from '../api/client';
import type { TokenPair, User } from '../api/types';

interface AuthState {
  user: User | null;
  ready: boolean;
  login: (username: string, password: string) => Promise<void>;
  register: (username: string, password: string, nickname: string) => Promise<void>;
  setUser: (user: User) => void;
  logout: () => void;
  bootstrap: () => Promise<void>;
}

export const useAuth = create<AuthState>((set) => ({
  user: null,
  ready: false,

  login: async (username, password) => {
    const pair = await api<TokenPair>('/auth/login', {
      method: 'POST',
      body: JSON.stringify({ username, password }),
    });
    tokens.set(pair.access_token, pair.refresh_token);
    set({ user: pair.user, ready: true });
  },

  register: async (username, password, nickname) => {
    const pair = await api<TokenPair>('/auth/register', {
      method: 'POST',
      body: JSON.stringify({ username, password, nickname }),
    });
    tokens.set(pair.access_token, pair.refresh_token);
    set({ user: pair.user, ready: true });
  },

  setUser: (user) => set({ user }),

  logout: () => {
    tokens.clear();
    set({ user: null });
  },

  bootstrap: async () => {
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