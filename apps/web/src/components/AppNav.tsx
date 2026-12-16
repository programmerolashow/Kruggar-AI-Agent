"use client";

import { createContext, useCallback, useContext, useEffect, useState } from "react";
import { api } from "@/lib/api";
import type { Conversation, User } from "@/lib/types";

/** What the sidebar and the chat page share: the signed-in user and the conversation list. */
type AppNav = {
  me: User | null;
  conversations: Conversation[];
  loaded: boolean;
  refreshConversations: () => Promise<Conversation[]>;
};

const Ctx = createContext<AppNav | null>(null);

export function AppNavProvider({ children }: { children: React.ReactNode }) {
  const [me, setMe] = useState<User | null>(null);
  const [conversations, setConversations] = useState<Conversation[]>([]);
  const [loaded, setLoaded] = useState(false);

  const refreshConversations = useCallback(async () => {
    const list = await api<Conversation[]>("conversations");
    setConversations(list);
    setLoaded(true);
    return list;
  }, []);

  useEffect(() => {
    api<User>("me").then(setMe).catch(() => {});
    refreshConversations().catch(() => setLoaded(true));
  }, [refreshConversations]);

  return <Ctx.Provider value={{ me, conversations, loaded, refreshConversations }}>{children}</Ctx.Provider>;
}

export function useAppNav(): AppNav {
  const v = useContext(Ctx);
  if (!v) throw new Error("useAppNav outside AppNavProvider");
  return v;
}
