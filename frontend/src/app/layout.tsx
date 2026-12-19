import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "EvidenceIQ — Forensic Evidence Intelligence",
  description:
    "Enterprise forensic evidence intelligence platform with immutable custody, cited extraction, contradiction review, and governed AI analysis.",
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en">
      <body className="min-h-screen font-sans">{children}</body>
    </html>
  );
}
