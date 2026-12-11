import type { Metadata } from "next";
import type { ReactNode } from "react";
import { AppGuard } from "../../features/app/app-guard";

export const metadata: Metadata = {
  robots: { index: false, follow: false },
};

export default function AppSectionLayout({ children }: { children: ReactNode }) {
  return <AppGuard>{children}</AppGuard>;
}
