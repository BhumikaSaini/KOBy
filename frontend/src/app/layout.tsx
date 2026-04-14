import type { Metadata } from "next";
import { Inter } from "next/font/google";

import { Providers } from "./providers";
import "./globals.css";

const inter = Inter({ subsets: ["latin"], variable: "--font-inter" });

export const metadata: Metadata = {
  title: "KOBy — Kubernetes Operator Bot",
  description:
    "Agentic AI platform for hierarchical multi-agent Kubernetes troubleshooting and patching with human-in-the-loop approval.",
};

/**
 * RootLayout wraps every page with the HTML shell and global providers.
 *
 * @param children - Page content injected by Next.js.
 */
export default function RootLayout({
  children,
}: {
  children: React.ReactNode;
}) {
  return (
    <html lang="en" className={inter.variable}>
      <body className="h-screen overflow-hidden antialiased font-sans">
        <Providers>{children}</Providers>
      </body>
    </html>
  );
}
