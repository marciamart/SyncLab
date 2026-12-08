import type { ReactNode } from "react";
import { AppHeader } from "./AppHeader";

export function AppShell({ children }: { children: ReactNode }) {
  return (
    <div className="min-h-screen bg-background">
      <AppHeader />
      <main className="mx-auto max-w-6xl px-6 py-10">{children}</main>
      <footer className="border-t">
        <div className="mx-auto flex max-w-6xl items-center justify-between px-6 py-4 text-xs text-muted-foreground">
          <span>SyncLab · Gestão de ambientes virtuais</span>
          <span className="font-mono">IP: 10.0.12.47</span>
        </div>
      </footer>
    </div>
  );
}
