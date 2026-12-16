"use client";

import Link from "next/link";
import { usePathname, useSearchParams } from "next/navigation";
import { Suspense, useEffect, useState } from "react";
import { authPost } from "@/lib/api";
import { AppNavProvider, useAppNav } from "./AppNav";
import {
  AuditIcon, CloseIcon, KruggarMark, LogoutIcon, MemoryIcon, NewChatIcon, PanelIcon, ShieldIcon, TasksIcon,
} from "./icons";

const PAGES = [
  { href: "/tasks", label: "Tasks", Icon: TasksIcon },
  { href: "/confirmations", label: "Approvals", Icon: ShieldIcon },
  { href: "/memory", label: "Memory", Icon: MemoryIcon },
  { href: "/audit", label: "Audit", Icon: AuditIcon },
] as const;

const COLLAPSED_KEY = "kruggar.sidebarCollapsed";

/**
 * App frame: a full-height sidebar (brand, new chat, pages, recent conversations, account) and the
 * page beside it. Below md the sidebar is a slide-over drawer; at md and up it can be collapsed.
 * The frame is exactly the viewport (100dvh), so only the sidebar list and the page content scroll.
 */
export function Shell({ children }: { children: React.ReactNode }) {
  return (
    <AppNavProvider>
      <Frame>{children}</Frame>
    </AppNavProvider>
  );
}

function Frame({ children }: { children: React.ReactNode }) {
  const pathname = usePathname();
  const [drawerOpen, setDrawerOpen] = useState(false);
  const [collapsed, setCollapsed] = useState(false);
  const isChat = pathname === "/";

  useEffect(() => setCollapsed(localStorage.getItem(COLLAPSED_KEY) === "1"), []);

  function toggleCollapsed() {
    setCollapsed((c) => {
      localStorage.setItem(COLLAPSED_KEY, c ? "0" : "1");
      return !c;
    });
  }

  // Close the drawer on Escape (mobile).
  useEffect(() => {
    if (!drawerOpen) return;
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && setDrawerOpen(false);
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [drawerOpen]);

  return (
    <div className="flex h-dvh w-full overflow-hidden bg-background">
      {drawerOpen && (
        <div className="fixed inset-0 z-30 bg-black/60 md:hidden" onClick={() => setDrawerOpen(false)} aria-hidden="true" />
      )}
      <aside
        className={`fixed inset-y-0 left-0 z-40 flex w-[min(18rem,85vw)] flex-col border-r border-line bg-sidebar transition-transform duration-200 md:static md:z-auto md:w-64 md:translate-x-0 md:transition-none ${
          drawerOpen ? "translate-x-0" : "-translate-x-full"
        } ${collapsed ? "md:hidden" : ""}`}
        aria-label="Sidebar"
      >
        <Sidebar onNavigate={() => setDrawerOpen(false)} onClose={() => setDrawerOpen(false)} onCollapse={toggleCollapsed} />
      </aside>

      <div className="flex min-w-0 flex-1 flex-col">
        <header className="flex h-12 shrink-0 items-center gap-2 px-2 md:px-3">
          <button className="icon-btn md:hidden" onClick={() => setDrawerOpen(true)} aria-label="Open sidebar">
            <PanelIcon />
          </button>
          {collapsed && (
            <>
              <button className="icon-btn hidden md:inline-flex" onClick={toggleCollapsed} aria-label="Expand sidebar">
                <PanelIcon />
              </button>
              <Link href="/" className="icon-btn hidden md:inline-flex" aria-label="New chat"><NewChatIcon /></Link>
            </>
          )}
          <span className="truncate text-sm font-medium md:hidden">Kruggar</span>
          <Link href="/" className="icon-btn ml-auto md:hidden" aria-label="New chat"><NewChatIcon /></Link>
        </header>
        <main className="flex min-h-0 flex-1 flex-col overflow-y-auto">
          {isChat ? children : <div className="mx-auto w-full max-w-5xl px-4 pb-8 md:px-6">{children}</div>}
        </main>
      </div>
    </div>
  );
}

function Sidebar({ onNavigate, onClose, onCollapse }: { onNavigate: () => void; onClose: () => void; onCollapse: () => void }) {
  const pathname = usePathname();
  const { me } = useAppNav();
  const [leaving, setLeaving] = useState(false);

  async function signOut() {
    setLeaving(true);
    await authPost("logout").catch(() => {});
    window.location.href = "/login";
  }

  const name = me?.display_name || me?.email || "";
  const initials = (me?.display_name || me?.email || "?")
    .split(/[\s@.]+/).filter(Boolean).slice(0, 2).map((s) => s[0]!.toUpperCase()).join("");

  return (
    <>
      <div className="flex h-12 shrink-0 items-center gap-2 px-3">
        <Link href="/" onClick={onNavigate} className="flex items-center gap-2 font-semibold tracking-tight">
          <KruggarMark className="size-6" /> Kruggar
        </Link>
        <button className="icon-btn ml-auto hidden md:inline-flex" onClick={onCollapse} aria-label="Collapse sidebar">
          <PanelIcon />
        </button>
        <button className="icon-btn ml-auto md:hidden" onClick={onClose} aria-label="Close sidebar">
          <CloseIcon />
        </button>
      </div>

      <nav className="shrink-0 space-y-0.5 px-2 pb-2">
        <Link href="/" onClick={onNavigate}
              className={`nav-item ${pathname === "/" ? "bg-line/80 text-foreground" : ""}`}>
          <NewChatIcon /> New chat
        </Link>
        {PAGES.map(({ href, label, Icon }) => (
          <Link key={href} href={href} onClick={onNavigate}
                className={`nav-item ${pathname.startsWith(href) ? "bg-line/80 text-foreground" : ""}`}>
            <Icon /> {label}
          </Link>
        ))}
      </nav>

      <div className="min-h-0 flex-1 overflow-y-auto px-2 pb-2">
        <p className="px-3 pb-1 pt-4 text-xs font-medium text-muted">Recents</p>
        <Suspense fallback={null}>
          <Recents onNavigate={onNavigate} />
        </Suspense>
      </div>

      <div className="shrink-0 border-t border-line p-2">
        <div className="flex items-center gap-3 rounded-xl px-2 py-2">
          <span className="grid size-8 shrink-0 place-items-center rounded-full bg-line text-xs font-semibold">{initials}</span>
          <div className="min-w-0 flex-1">
            <p className="truncate text-sm font-medium">{name}</p>
            {me?.display_name && <p className="truncate text-xs text-muted">{me.email}</p>}
          </div>
          <button className="icon-btn" onClick={signOut} disabled={leaving} aria-label="Sign out" title="Sign out">
            <LogoutIcon />
          </button>
        </div>
      </div>
    </>
  );
}

function Recents({ onNavigate }: { onNavigate: () => void }) {
  const { conversations, loaded } = useAppNav();
  const pathname = usePathname();
  const active = useSearchParams().get("c");
  if (!loaded) return <p className="px-3 py-1.5 text-sm text-muted">Loading…</p>;
  if (conversations.length === 0) return <p className="px-3 py-1.5 text-sm text-muted">No conversations yet</p>;
  return (
    <ul className="space-y-0.5" aria-label="Recent conversations">
      {conversations.map((c) => (
        <li key={c.id}>
          <Link href={`/?c=${c.id}`} onClick={onNavigate}
                className={`block truncate rounded-xl px-3 py-1.5 text-sm ${
                  pathname === "/" && active === c.id ? "bg-line/80 text-foreground" : "text-foreground/85 hover:bg-line/50"
                }`}>
            {c.title ?? "New conversation"}
          </Link>
        </li>
      ))}
    </ul>
  );
}
