import { createElement } from "react";
import { zodResolver } from "@hookform/resolvers/zod";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { createContext, useCallback, useContext, useEffect, useMemo, useState } from "react";
import { useForm } from "react-hook-form";
import { z } from "zod";

export type AuthUser = {
  id: number;
  nome: string;
  siape: string;
  created_at: string;
};

export type ApiError = {
  status?: number;
  message: string;
  fields?: Record<string, string[]>;
};

const AUTH_TOKEN_KEY = "synclab.auth.token";
const AUTH_USER_KEY = "synclab.auth.user";

const API_BASE_URL =
  (import.meta.env.VITE_API_BASE_URL as string | undefined) ?? "http://127.0.0.1:8000";

const loginSchema = z.object({
  siape: z
    .string()
    .trim()
    .regex(/^\d{3,}$/, "SIAPE deve conter apenas números e ter pelo menos 3 dígitos."),
  senha: z
    .string()
    .min(8, "A senha deve ter pelo menos 8 caracteres.")
    .regex(/^\S+$/, "A senha não pode conter espaços em branco."),
});

const registerSchema = z
  .object({
    nome: z.string().trim().min(3, "Informe seu nome completo."),
    siape: z
      .string()
      .trim()
      .regex(/^\d{3,}$/, "SIAPE deve conter apenas números e ter pelo menos 3 dígitos."),
    senha: z
      .string()
      .min(8, "A senha deve ter pelo menos 8 caracteres.")
      .regex(/^\S+$/, "A senha não pode conter espaços em branco."),
    confirmar_senha: z.string().min(8, "A confirmação de senha deve ter pelo menos 8 caracteres."),
  })
  .refine((data) => data.senha === data.confirmar_senha, {
    message: "A confirmação de senha não confere.",
    path: ["confirmar_senha"],
  });

export type LoginInput = z.infer<typeof loginSchema>;
export type RegisterInput = z.infer<typeof registerSchema>;

type AuthContextValue = {
  user: AuthUser | null;
  token: string | null;
  isAuthenticated: boolean;
  isSessionLoading: boolean;
  getAuthHeaders: () => Record<string, string>;
  setSession: (token: string, user: AuthUser) => void;
  clearSession: () => void;
};

const AuthContext = createContext<AuthContextValue | undefined>(undefined);

export function useAuthContext() {
  const ctx = useContext(AuthContext);
  if (!ctx) {
    throw new Error("useAuthContext must be used inside AuthProvider.");
  }
  return ctx;
}

export function AuthProvider({ children }: { children: import("react").ReactNode }) {
  const [token, setToken] = useState<string | null>(() =>
    typeof window !== "undefined" ? window.localStorage.getItem(AUTH_TOKEN_KEY) : null,
  );
  const [user, setUser] = useState<AuthUser | null>(() => {
    if (typeof window === "undefined") return null;
    const raw = window.localStorage.getItem(AUTH_USER_KEY);
    if (!raw) return null;
    try {
      return JSON.parse(raw) as AuthUser;
    } catch {
      return null;
    }
  });
  const queryClient = useQueryClient();

  const setSession = useCallback((nextToken: string, nextUser: AuthUser) => {
    setToken(nextToken);
    setUser(nextUser);
    window.localStorage.setItem(AUTH_TOKEN_KEY, nextToken);
    window.localStorage.setItem(AUTH_USER_KEY, JSON.stringify(nextUser));
  }, []);

  const clearSession = useCallback(() => {
    setToken(null);
    setUser(null);
    window.localStorage.removeItem(AUTH_TOKEN_KEY);
    window.localStorage.removeItem(AUTH_USER_KEY);
    queryClient.clear();
  }, [queryClient]);

  const getAuthHeaders = useCallback((): Record<string, string> => {
    if (!token) return {};
    return { Authorization: `Bearer ${token}` };
  }, [token]);

  const meQuery = useQuery<AuthUser, ApiError>({
    queryKey: ["auth", "me", token],
    queryFn: () => fetchMe(getAuthHeaders()),
    enabled: Boolean(token),
    retry: 1,
  });

  useEffect(() => {
    if (!meQuery.data) return;
    setUser(meQuery.data);
    window.localStorage.setItem(AUTH_USER_KEY, JSON.stringify(meQuery.data));
  }, [meQuery.data]);

  useEffect(() => {
    if (meQuery.error) {
      clearSession();
    }
  }, [meQuery.error, clearSession]);

  const value = useMemo<AuthContextValue>(
    () => ({
      user,
      token,
      isAuthenticated: Boolean(user && token),
      isSessionLoading: meQuery.isFetching,
      getAuthHeaders,
      setSession,
      clearSession,
    }),
    [user, token, meQuery.isFetching, getAuthHeaders, setSession, clearSession],
  );

  return createElement(AuthContext.Provider, { value }, children);
}

function parseApiError(payload: unknown, fallbackStatus?: number): ApiError {
  if (payload && typeof payload === "object") {
    const record = payload as Record<string, unknown>;
    const message =
      typeof record.detail === "string"
        ? record.detail
        : Array.isArray(record.detail)
          ? "Verifique os campos informados."
          : "Falha na requisição.";
    const fields: Record<string, string[]> = {};
    if (Array.isArray(record.detail)) {
      for (const issue of record.detail as Array<Record<string, unknown>>) {
        const field =
          Array.isArray(issue.loc) && issue.loc.length > 1 ? String(issue.loc[1]) : undefined;
        const errorMessage = typeof issue.msg === "string" ? issue.msg : "Campo inválido.";
        if (field) {
          fields[field] = fields[field] ?? [];
          fields[field].push(errorMessage);
        }
      }
    }
    return {
      status: typeof record.status === "number" ? record.status : fallbackStatus,
      message,
      fields,
    };
  }
  return { status: fallbackStatus, message: "Falha na requisição." };
}

async function safeRequest<T>(path: string, init: RequestInit): Promise<T> {
  const url = path.startsWith("http") ? path : `${API_BASE_URL}${path}`;
  const response = await fetch(url, {
    ...init,
    headers: {
      "Content-Type": "application/json",
      ...(init.headers ?? {}),
    },
  });

  let parsed: unknown = null;
  try {
    parsed = await response.json();
  } catch {
    parsed = null;
  }

  if (!response.ok) {
    throw parseApiError(parsed, response.status);
  }

  return parsed as T;
}

export async function fetchMe(headers: Record<string, string>): Promise<AuthUser> {
  return safeRequest<AuthUser>("/api/v1/auth/me", {
    method: "GET",
    headers,
  });
}

export async function loginRequest(
  input: LoginInput,
): Promise<{ access_token: string; expires_at: string }> {
  return safeRequest<{ access_token: string; expires_at: string }>("/api/v1/auth/login", {
    method: "POST",
    body: JSON.stringify(input),
  });
}

export async function registerRequest(input: RegisterInput): Promise<AuthUser> {
  return safeRequest<AuthUser>("/api/v1/auth/register", {
    method: "POST",
    body: JSON.stringify(input),
  });
}

export async function logoutRequest(headers: Record<string, string>): Promise<{ message: string }> {
  return safeRequest<{ message: string }>("/api/v1/auth/logout", {
    method: "POST",
    headers,
  });
}

export function useAuthApi() {
  const queryClient = useQueryClient();
  const { getAuthHeaders, setSession, clearSession } = useAuthContext();

  const loginMutation = useMutation<
    { user: AuthUser; token: string; expires_at: string },
    ApiError,
    LoginInput
  >({
    mutationFn: async (input) => {
      const loginData = await loginRequest(input);
      const headers = { Authorization: `Bearer ${loginData.access_token}` };
      const user = await fetchMe(headers);
      return { user, token: loginData.access_token, expires_at: loginData.expires_at };
    },
    onSuccess: (data) => {
      setSession(data.token, data.user);
      queryClient.setQueryData(["auth", "me", data.token], data.user);
    },
  });

  const registerMutation = useMutation<AuthUser, ApiError, RegisterInput>({
    mutationFn: async (input) => registerRequest(input),
  });

  const logoutMutation = useMutation<void, ApiError, void>({
    mutationFn: async () => {
      await logoutRequest(getAuthHeaders());
    },
    onSettled: () => {
      clearSession();
    },
  });

  return { loginMutation, registerMutation, logoutMutation };
}

export function useLoginForm() {
  return useForm<LoginInput>({
    resolver: zodResolver(loginSchema),
    defaultValues: { siape: "", senha: "" },
    mode: "onTouched",
  });
}

export function useRegisterForm() {
  return useForm<RegisterInput>({
    resolver: zodResolver(registerSchema),
    defaultValues: { nome: "", siape: "", senha: "", confirmar_senha: "" },
    mode: "onTouched",
  });
}

export function extractFieldErrors(error: ApiError | null): Record<string, string | undefined> {
  if (!error?.fields) return {};
  return Object.fromEntries(
    Object.entries(error.fields).map(([key, value]) => [key, value[0] ?? "Campo inválido."]),
  );
}

export function formatApiErrorMessage(error: ApiError | null): string | null {
  if (!error) return null;
  if (error.fields && Object.keys(error.fields).length > 0) {
    return "Verifique os campos informados.";
  }
  return error.message ?? "Falha na requisição.";
}

export { API_BASE_URL };
