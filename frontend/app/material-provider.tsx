"use client";

import { AppRouterCacheProvider } from "@mui/material-nextjs/v16-appRouter";
import { ThemeProvider } from "@mui/material/styles";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import type { ReactNode } from "react";
import { registerAuthLostHandler, subscribeAuthSync } from "../lib/api/client";
import { buildLoginRedirectUrl } from "../lib/api/redirect";
import { ToastProvider } from "../ui/Toast";
import { theme } from "./theme";

export function MaterialProvider({ children }: { children: ReactNode }) {
  const [queryClient] = useState(
    () =>
      new QueryClient({
        defaultOptions: {
          queries: {
            staleTime: 30_000,
            retry: false,
            refetchOnWindowFocus: false,
          },
        },
      }),
  );

  useEffect(() => {
    registerAuthLostHandler((redirectUrl) => {
      queryClient.clear();
      window.location.replace(redirectUrl);
    });

    const unsubscribe = subscribeAuthSync((event) => {
      if (event.type === "refreshed") {
        void queryClient.invalidateQueries({ queryKey: ["v2"] });
      } else if (event.type === "logged_out") {
        queryClient.clear();
        const { pathname, search } = window.location;
        if ((pathname === "/app" || pathname.startsWith("/app/")) && !pathname.startsWith("/app/dev")) {
          window.location.replace(buildLoginRedirectUrl(`${pathname}${search}`));
        }
      }
    });

    return () => {
      unsubscribe();
      registerAuthLostHandler(null);
    };
  }, [queryClient]);

  return (
    <AppRouterCacheProvider options={{ enableCssLayer: true }}>
      <ThemeProvider theme={theme}>
        <QueryClientProvider client={queryClient}>
          <ToastProvider>{children}</ToastProvider>
        </QueryClientProvider>
      </ThemeProvider>
    </AppRouterCacheProvider>
  );
}
