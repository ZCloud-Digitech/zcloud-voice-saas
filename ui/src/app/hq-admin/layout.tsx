import type { Metadata } from "next";

export const metadata: Metadata = {
  title: "HQ Admin · Z Cloud Voice",
  robots: { index: false, follow: false },
};

export default function HqLayout({ children }: { children: React.ReactNode }) {
  return <div className="min-h-screen bg-background text-foreground">{children}</div>;
}
