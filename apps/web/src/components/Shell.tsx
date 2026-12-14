"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { useState } from "react";
import { authPost } from "@/lib/api";

const NAV = [
  { href: "/", label: "Chat" },
  { href: "/tasks", label: "Tasks" },
  { href: "/confirmations", label: "Approvals" },
  { href: "/memory", label: "Memory" },
  { href: "/audit", label: "Audit" },
] as const;

export function Shell({ children }: { children: React.ReactNode }) {
  const pathname = usePathname();
  const [leaving, setLeaving] = useState(false);

  async function signOut() {
    setLeaving(true);
    await authPost("logout").catch(() => {});
    window.location.href = "/login";
  }

  return (
    <div className="flex min-h-screen flex-col">
      <header className="sticky top-0 z-10 border-b border-line bg-background/90 backdrop-blur">
        <div className="mx-auto flex max-w-6xl items-center gap-6 px-4 py-3">
          <span className="font-semibold tracking-tight">Kruggar</span>
          <nav className="flex flex-1 gap-1 overflow-x-auto">
            {NAV.map((n) => {
              const active = n.href === "/" ? pathname === "/" : pathname.startsWith(n.href);
              return (
                <Link key={n.href} href={n.href}
                      className={`rounded-full px-3 py-1.5 text-sm ${active ? "bg-foreground text-background" : "text-muted hover:text-foreground"}`}>
                  {n.label}
                </Link>
              );
            })}
          </nav>
          <button className="btn-ghost" onClick={signOut} disabled={leaving}>Sign out</button>
        </div>
      </header>
      <main className="mx-auto w-full max-w-6xl flex-1 px-4 py-6">{children}</main>
    </div>
  );
}
