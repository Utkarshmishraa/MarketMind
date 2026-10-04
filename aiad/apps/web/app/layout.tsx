import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "AIAD Workspace",
  description: "Local-first AI orchestration: hardware, models, routing and measured trust",
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en">
      <body>{children}</body>
    </html>
  );
}
