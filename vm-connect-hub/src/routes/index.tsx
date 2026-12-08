import { createFileRoute, useNavigate, useSearch } from "@tanstack/react-router";
import { useEffect, useState } from "react";
import { Server, Eye, EyeOff, Loader2, Wifi } from "lucide-react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Card, CardContent } from "@/components/ui/card";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import {
  AuthProvider as _APUnused,
  extractFieldErrors,
  formatApiErrorMessage,
  useAuthApi,
  useLoginForm,
  useRegisterForm,
} from "@/api/auth";
import { useRouteGuard } from "@/hooks/useRouteGuard";

const _ = _APUnused;

export const Route = createFileRoute("/")({
  head: () => ({
    meta: [
      { title: "Entrar · SyncLab" },
      {
        name: "description",
        content: "Autenticação administrativa da plataforma SyncLab com SIAPE e senha.",
      },
    ],
  }),
  component: LoginPage,
  validateSearch: (search: Record<string, unknown>): { redirect?: string } => ({
    redirect: typeof search.redirect === "string" ? search.redirect : undefined,
  }),
});

function LoginPage() {
  useRouteGuard({ redirectIfAuthenticated: "/onboarding" });
  const navigate = useNavigate();
  const { redirect } = useSearch({ from: "/" });
  const [view, setView] = useState<"login" | "cadastro">("login");

  const loginForm = useLoginForm();
  const registerForm = useRegisterForm();
  const { loginMutation, registerMutation } = useAuthApi();

  const [showLoginSenha, setShowLoginSenha] = useState(false);
  const [showCadastroSenha, setShowCadastroSenha] = useState(false);
  const [showConfirmarSenha, setShowConfirmarSenha] = useState(false);
  const [ip, setIp] = useState("Detectando…");

  useEffect(() => {
    const t = setTimeout(() => setIp("10.0.12.47"), 600);
    return () => clearTimeout(t);
  }, []);

  const loginApiError = loginMutation.error;
  const registerApiError = registerMutation.error;

  const handleLoginSubmit = loginForm.handleSubmit(async (values) => {
    loginForm.clearErrors();
    try {
      await loginMutation.mutateAsync(values);
      toast.success("Autenticação realizada com sucesso.");
      void navigate({ to: (redirect as never) ?? "/onboarding", replace: true });
    } catch {
      toast.error("Não foi possível entrar. Verifique suas credenciais.");
    }
  });

  const handleRegisterSubmit = registerForm.handleSubmit(async (values) => {
    registerForm.clearErrors();
    try {
      await registerMutation.mutateAsync(values);
      toast.success("Conta criada com sucesso. Agora você pode entrar.");
      setView("login");
      loginForm.reset({ siape: values.siape, senha: "" });
    } catch (error) {
      const message = formatApiErrorMessage(error as never);
      const fieldErrors = extractFieldErrors(error as never);
      if (Object.keys(fieldErrors).length > 0) {
        registerForm.setError("root.server", {
          type: "server",
          message: message ?? "Verifique os campos abaixo.",
        });
        for (const [key, value] of Object.entries(fieldErrors)) {
          const typedKey = key as keyof typeof values;
          const existing = registerForm.formState.errors[typedKey]?.message;
          if (!existing) {
            registerForm.setError(typedKey, { type: "server", message: value });
          }
        }
      }
      toast.error(message ?? "Não foi possível finalizar o cadastro.");
    }
  });

  const loginFieldErrors = extractFieldErrors(loginApiError);
  const registerFieldErrors = extractFieldErrors(registerApiError);
  const loginErrorMessage = formatApiErrorMessage(loginApiError);
  const registerErrorMessage = formatApiErrorMessage(registerApiError);

  return (
    <div className="flex min-h-screen flex-col bg-background">
      <main className="flex flex-1 items-center justify-center px-6 py-12">
        <div className="w-full max-w-lg">
          <div className="mb-10 flex flex-col items-center text-center">
            <div className="mb-4 flex h-12 w-12 items-center justify-center rounded-lg bg-primary text-primary-foreground">
              <Server className="h-6 w-6" />
            </div>
            <h1 className="text-2xl font-semibold tracking-tight">Bem-vindo ao SyncLab</h1>
            <p className="mt-2 text-sm text-muted-foreground">
              Acesso administrativo para a equipe do laboratório.
            </p>
          </div>

          <Card>
            <CardContent className="p-6">
              <div className="mb-6 flex rounded-md bg-muted p-1 text-sm">
                <button
                  type="button"
                  onClick={() => setView("login")}
                  className={`flex-1 rounded-md px-3 py-2 font-medium transition ${
                    view === "login"
                      ? "bg-background text-foreground shadow-sm"
                      : "text-muted-foreground hover:text-foreground"
                  }`}
                >
                  Entrar
                </button>
                <button
                  type="button"
                  onClick={() => setView("cadastro")}
                  className={`flex-1 rounded-md px-3 py-2 font-medium transition ${
                    view === "cadastro"
                      ? "bg-background text-foreground shadow-sm"
                      : "text-muted-foreground hover:text-foreground"
                  }`}
                >
                  Criar conta
                </button>
              </div>

              {view === "login" ? (
                <form className="space-y-5" onSubmit={handleLoginSubmit} noValidate>
                  {loginErrorMessage && !loginMutation.isPending ? (
                    <Alert variant="destructive">
                      <AlertTitle>Credenciais inválidas</AlertTitle>
                      <AlertDescription>{loginErrorMessage}</AlertDescription>
                    </Alert>
                  ) : null}

                  <div className="space-y-2">
                    <Label htmlFor="login-siape">SIAPE</Label>
                    <Input
                      id="login-siape"
                      autoComplete="username"
                      inputMode="numeric"
                      placeholder="000000"
                      {...loginForm.register("siape")}
                    />
                    <FieldError
                      message={loginForm.formState.errors.siape?.message ?? loginFieldErrors.siape}
                    />
                  </div>

                  <div className="space-y-2">
                    <div className="flex items-center justify-between">
                      <Label htmlFor="login-senha">Senha</Label>
                    </div>
                    <div className="relative">
                      <Input
                        id="login-senha"
                        type={showLoginSenha ? "text" : "password"}
                        autoComplete="current-password"
                        placeholder="Digite sua senha"
                        className="pr-11"
                        {...loginForm.register("senha")}
                      />
                      <button
                        type="button"
                        className="absolute right-3 top-1/2 -translate-y-1/2 text-muted-foreground hover:text-foreground"
                        onClick={() => setShowLoginSenha((value) => !value)}
                        tabIndex={-1}
                        aria-label={showLoginSenha ? "Ocultar senha" : "Mostrar senha"}
                      >
                        {showLoginSenha ? (
                          <EyeOff className="h-4 w-4" />
                        ) : (
                          <Eye className="h-4 w-4" />
                        )}
                      </button>
                    </div>
                    <FieldError
                      message={loginForm.formState.errors.senha?.message ?? loginFieldErrors.senha}
                    />
                  </div>

                  <Button
                    type="submit"
                    className="w-full"
                    disabled={loginMutation.isPending || loginForm.formState.isSubmitting}
                  >
                    {loginMutation.isPending ? (
                      <>
                        <Loader2 className="h-4 w-4 animate-spin" />
                        Entrando…
                      </>
                    ) : (
                      "Entrar"
                    )}
                  </Button>

                  <Button
                    type="button"
                    variant="secondary"
                    className="w-full"
                    onClick={() => {
                      setView("cadastro");
                      registerForm.reset();
                    }}
                  >
                    Criar conta
                  </Button>
                </form>
              ) : (
                <form className="space-y-5" onSubmit={handleRegisterSubmit} noValidate>
                  {registerErrorMessage && !registerMutation.isPending ? (
                    <Alert variant="destructive">
                      <AlertTitle>Cadastro não concluído</AlertTitle>
                      <AlertDescription>{registerErrorMessage}</AlertDescription>
                    </Alert>
                  ) : null}

                  <div className="space-y-2">
                    <Label htmlFor="cadastro-nome">Nome completo</Label>
                    <Input
                      id="cadastro-nome"
                      autoComplete="name"
                      placeholder="Nome e sobrenome"
                      {...registerForm.register("nome")}
                    />
                    <FieldError
                      message={
                        registerForm.formState.errors.nome?.message ?? registerFieldErrors.nome
                      }
                    />
                  </div>

                  <div className="space-y-2">
                    <Label htmlFor="cadastro-siape">SIAPE</Label>
                    <Input
                      id="cadastro-siape"
                      inputMode="numeric"
                      autoComplete="username"
                      placeholder="000000"
                      {...registerForm.register("siape")}
                    />
                    <FieldError
                      message={
                        registerForm.formState.errors.siape?.message ?? registerFieldErrors.siape
                      }
                    />
                  </div>

                  <div className="space-y-2">
                    <Label htmlFor="cadastro-senha">Senha</Label>
                    <div className="relative">
                      <Input
                        id="cadastro-senha"
                        type={showCadastroSenha ? "text" : "password"}
                        autoComplete="new-password"
                        placeholder="Mínimo de 8 caracteres"
                        className="pr-11"
                        {...registerForm.register("senha")}
                      />
                      <button
                        type="button"
                        className="absolute right-3 top-1/2 -translate-y-1/2 text-muted-foreground hover:text-foreground"
                        onClick={() => setShowCadastroSenha((value) => !value)}
                        tabIndex={-1}
                        aria-label={showCadastroSenha ? "Ocultar senha" : "Mostrar senha"}
                      >
                        {showCadastroSenha ? (
                          <EyeOff className="h-4 w-4" />
                        ) : (
                          <Eye className="h-4 w-4" />
                        )}
                      </button>
                    </div>
                    <FieldError
                      message={
                        registerForm.formState.errors.senha?.message ?? registerFieldErrors.senha
                      }
                    />
                  </div>

                  <div className="space-y-2">
                    <Label htmlFor="cadastro-confirmar-senha">Confirmar senha</Label>
                    <div className="relative">
                      <Input
                        id="cadastro-confirmar-senha"
                        type={showConfirmarSenha ? "text" : "password"}
                        autoComplete="new-password"
                        placeholder="Repita a senha"
                        className="pr-11"
                        {...registerForm.register("confirmar_senha")}
                      />
                      <button
                        type="button"
                        className="absolute right-3 top-1/2 -translate-y-1/2 text-muted-foreground hover:text-foreground"
                        onClick={() => setShowConfirmarSenha((value) => !value)}
                        tabIndex={-1}
                        aria-label={
                          showConfirmarSenha ? "Ocultar confirmação" : "Mostrar confirmação"
                        }
                      >
                        {showConfirmarSenha ? (
                          <EyeOff className="h-4 w-4" />
                        ) : (
                          <Eye className="h-4 w-4" />
                        )}
                      </button>
                    </div>
                    <FieldError
                      message={
                        registerForm.formState.errors.confirmar_senha?.message ??
                        registerFieldErrors.confirmar_senha
                      }
                    />
                  </div>

                  <Button
                    type="submit"
                    className="w-full"
                    disabled={registerMutation.isPending || registerForm.formState.isSubmitting}
                  >
                    {registerMutation.isPending ? (
                      <>
                        <Loader2 className="h-4 w-4 animate-spin" />
                        Criando conta…
                      </>
                    ) : (
                      "Criar conta"
                    )}
                  </Button>

                  <Button
                    type="button"
                    variant="secondary"
                    className="w-full"
                    onClick={() => {
                      setView("login");
                      loginForm.reset();
                    }}
                  >
                    Voltar para login
                  </Button>
                </form>
              )}
            </CardContent>
          </Card>
        </div>
      </main>

      <footer className="border-t">
        <div className="mx-auto flex max-w-6xl items-center justify-between px-6 py-4 text-xs text-muted-foreground">
          <span>SyncLab · Autenticação administrativa</span>
          <span className="inline-flex items-center gap-1.5 font-mono">
            <Wifi className="h-3.5 w-3.5" />
            IP detectado: {ip}
          </span>
        </div>
      </footer>
    </div>
  );
}

function FieldError({ message }: { message?: string | null }) {
  if (!message) return null;
  return <p className="text-xs text-destructive">{message}</p>;
}
