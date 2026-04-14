"use client";

import React from "react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";

/** Singleton QueryClient — stable across re-renders in this client component. */
const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      retry: 1,
      refetchOnWindowFocus: false,
    },
  },
});

/**
 * Providers wraps children with all client-side React context providers.
 *
 * @param children - The app page content.
 */
export function Providers({ children }: { children: React.ReactNode }) {
  return (
    <QueryClientProvider client={queryClient}>{children}</QueryClientProvider>
  );
}
