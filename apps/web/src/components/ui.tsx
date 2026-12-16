"use client";

const TONE: Record<string, string> = {
  completed: "bg-emerald-100 text-emerald-800 dark:bg-emerald-950 dark:text-emerald-300",
  succeeded: "bg-emerald-100 text-emerald-800 dark:bg-emerald-950 dark:text-emerald-300",
  approved: "bg-emerald-100 text-emerald-800 dark:bg-emerald-950 dark:text-emerald-300",
  failed: "bg-red-100 text-red-800 dark:bg-red-950 dark:text-red-300",
  blocked: "bg-red-100 text-red-800 dark:bg-red-950 dark:text-red-300",
  declined: "bg-stone-200 text-stone-700 dark:bg-stone-800 dark:text-stone-300",
  cancelled: "bg-stone-200 text-stone-700 dark:bg-stone-800 dark:text-stone-300",
  expired: "bg-stone-200 text-stone-700 dark:bg-stone-800 dark:text-stone-300",
  awaiting_confirmation: "bg-amber-100 text-amber-800 dark:bg-amber-950 dark:text-amber-300",
  awaiting_permission: "bg-amber-100 text-amber-800 dark:bg-amber-950 dark:text-amber-300",
  pending: "bg-amber-100 text-amber-800 dark:bg-amber-950 dark:text-amber-300",
};

export function Badge({ value }: { value: string }) {
  const tone = TONE[value] ?? "bg-indigo-100 text-indigo-800 dark:bg-indigo-950 dark:text-indigo-300";
  return <span className={`inline-block rounded-full px-2 py-0.5 text-xs font-medium ${tone}`}>{value.replaceAll("_", " ")}</span>;
}

export const RISK_LABEL: Record<number, string> = { 1: "safe", 2: "sensitive", 3: "critical" };

export function RiskBadge({ level }: { level: number }) {
  const tone =
    level >= 3 ? "border-red-300 text-red-700 dark:border-red-900 dark:text-red-400"
    : level === 2 ? "border-amber-300 text-amber-700 dark:border-amber-900 dark:text-amber-400"
    : "border-line text-muted";
  return <span className={`inline-block rounded-full border px-2 py-0.5 text-xs ${tone}`}>risk {level} · {RISK_LABEL[level] ?? "?"}</span>;
}

export function when(iso: string | null | undefined): string {
  if (!iso) return "—";
  return new Date(iso).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" });
}

export function ErrorNote({ error }: { error: string | null }) {
  if (!error) return null;
  return <p role="alert" className="rounded-xl bg-red-50 px-3 py-2 text-sm text-red-800 dark:bg-red-950 dark:text-red-300">{error}</p>;
}

export function PageHeader({ title, children }: { title: string; children?: React.ReactNode }) {
  return (
    <div className="mb-6 flex items-center justify-between gap-4">
      <h1 className="text-xl font-semibold tracking-tight">{title}</h1>
      <div className="flex gap-2">{children}</div>
    </div>
  );
}
