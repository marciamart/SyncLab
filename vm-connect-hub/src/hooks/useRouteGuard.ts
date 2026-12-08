import { useEffect } from "react";
import { useNavigate, useLocation } from "@tanstack/react-router";
import { toast } from "sonner";
import { useAuthContext } from "@/api/auth";

export type UseRouteGuardOptions = {
  requireAuth?: boolean;
  redirectTo?: string;
  redirectIfAuthenticated?: string;
};

export function useRouteGuard(options: UseRouteGuardOptions = {}) {
  const { requireAuth = false, redirectTo = "/", redirectIfAuthenticated } = options;
  const navigate = useNavigate();
  const location = useLocation();
  const { isAuthenticated, isSessionLoading } = useAuthContext();

  useEffect(() => {
    if (isSessionLoading) return;

    if (requireAuth && !isAuthenticated) {
      toast.warning("Faça login para acessar essa página.");
      void navigate({
        to: redirectTo,
        search: { redirect: location.pathname },
        replace: true,
      });
      return;
    }

    if (redirectIfAuthenticated && isAuthenticated) {
      void navigate({ to: redirectIfAuthenticated, replace: true });
    }
  }, [
    isAuthenticated,
    isSessionLoading,
    requireAuth,
    redirectTo,
    redirectIfAuthenticated,
    navigate,
    location.pathname,
  ]);

  return { isAuthenticated, isSessionLoading };
}
