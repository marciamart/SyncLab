import { createFileRoute, Outlet } from "@tanstack/react-router";
import { AppShell } from "@/components/AppShell";
import { useRouteGuard } from "@/hooks/useRouteGuard";

export const Route = createFileRoute("/settings")({
  component: SettingsLayout,
});

function SettingsLayout() {
  useRouteGuard({ requireAuth: true });
  return (
    <AppShell>
      <Outlet />
    </AppShell>
  );
}
