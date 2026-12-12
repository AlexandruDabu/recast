import type { Metadata } from "next";
import { Geist, JetBrains_Mono } from "next/font/google";
import { Toaster } from "@/components/ui/sonner";
import { TopNav } from "@/components/hack/top-nav";
import { StatusBar } from "@/components/hack/status-bar";
import "./globals.css";

const geistSans = Geist({
  variable: "--font-geist-sans",
  subsets: ["latin", "latin-ext"],
});

const jetbrainsMono = JetBrains_Mono({
  variable: "--font-jetbrains-mono",
  subsets: ["latin", "latin-ext"],
});

export const metadata: Metadata = {
  title: "RECAST // reverseAI",
  description:
    "Shoot once. Sell forever. Decompile any sponsored video and recast it for a new brand, product or market.",
};

export default function RootLayout({ children }: LayoutProps<"/">) {
  return (
    <html
      lang="en"
      className={`dark ${geistSans.variable} ${jetbrainsMono.variable} h-full antialiased`}
    >
      <body className="flex min-h-full flex-col">
        <TopNav />
        <main className="flex flex-1 flex-col pb-8">{children}</main>
        <StatusBar />
        <div className="crt-overlay" aria-hidden />
        <Toaster theme="dark" position="bottom-right" />
      </body>
    </html>
  );
}
