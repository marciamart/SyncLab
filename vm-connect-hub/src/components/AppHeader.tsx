import { Link, useRouterState } from "@tanstack/react-router";
import { Loader2, LogOut, Server, UserRound } from "lucide-react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { Avatar, AvatarFallback } from "@/components/ui/avatar";
import { cn } from "@/lib/utils";
import { useAuthApi, useAuthContext } from "@/api/auth";

const nav = [
  { to: "/onboarding", label: "Primeiro acesso" },
  { to: "/dashboard", label: "Painel" },
  { to: "/status", label: "Status" },
  { to: "/testes", label: "Testes" },
  { to: "/settings", label: "Configurações" },
] as const;

export function AppHeader() {
  const { location } = useRouterState();
  const { user, isSessionLoading } = useAuthContext();
  const { logoutMutation } = useAuthApi();

  const handleLogout = async () => {
    try {
      await logoutMutation.mutateAsync();
      toast.success("Sessão encerrada com sucesso.");
    } catch {
      toast.info("Sessão local foi encerrada.");
    }
  };

  return (
    <header className="sticky top-0 z-40 border-b bg-background/80 backdrop-blur supports-[backdrop-filter]:bg-background/60">
      <div className="mx-auto flex h-16 max-w-6xl items-center justify-between gap-4 px-6">
        <Link to="/dashboard" className="flex items-center gap-2">
          <div className="flex h-8 w-8 items-center justify-center rounded-md bg-primary text-primary-foreground">
            <Server className="h-4 w-4" />
          </div>
          <span className="text-sm font-semibold tracking-tight">SyncLab</span>
        </Link>

        <nav className="hidden items-center gap-1 md:flex">
          {nav.map((item) => {
            const active =
              location.pathname === item.to ||
              (item.to !== "/dashboard" && location.pathname.startsWith(item.to));
            return (
              <Link
                key={item.to}
                to={item.to}
                className={cn(
                  "rounded-md px-3 py-1.5 text-sm font-medium text-muted-foreground transition-colors hover:text-foreground",
                  active && "bg-accent text-accent-foreground",
                )}
              >
                {item.label}
              </Link>
            );
          })}
        </nav>

        <div className="flex items-center gap-2">
          <div className="hidden items-center gap-2 sm:flex">
            {isSessionLoading ? (
              <Loader2 className="h-4 w-4 animate-spin text-muted-foreground" />
            ) : user ? (
              <Avatar className="h-8 w-8 border">
                <AvatarFallback className="bg-primary text-xs font-semibold text-primary-foreground">
                  {user.nome.slice(0, 2).toUpperCase()}
                </AvatarFallback>
              </Avatar>
            ) : (
              <UserRound className="h-4 w-4 text-muted-foreground" />
            )}
            <div className="hidden flex-col text-xs md:flex">
              <span className="font-medium text-foreground">{user?.nome ?? "Convidado"}</span>
              {user ? (
                <span className="text-muted-foreground">SIAPE {user.siape}</span>
              ) : (
                <span className="text-muted-foreground">Acesso administrativo</span>
              )}
            </div>
          </div>
          <Button
            variant="ghost"
            size="sm"
            className="gap-2 text-muted-foreground"
            onClick={() => void handleLogout()}
            disabled={logoutMutation.isPending}
          >
            {logoutMutation.isPending ? (
              <Loader2 className="h-4 w-4 animate-spin" />
            ) : (
              <LogOut className="h-4 w-4" />
            )}
            <span className="hidden sm:inline">Sair</span>
          </Button>
        </div>
      </div>
    </header>
  );
}
