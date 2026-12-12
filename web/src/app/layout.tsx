import type { Metadata } from "next";
import { Geist, JetBrains_Mono } from "next/font/google";
import { Toaster } from "@/components/ui/sonner";
import { TopNav } from "@/components/hack/top-nav";
import { JobBar } from "@/components/hack/job-bar";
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
    "Creators make the content. We run everything else: research, creator vetting, negotiation on your budget, and recasting every video for new products, cities and countries.",
};

export default function RootLayout({ children }: LayoutProps<"/">) {
  return (
    <html
      lang="en"
      className={`dark ${geistSans.variable} ${jetbrainsMono.variable} h-full antialiased`}
    >
      <body className="flex min-h-full flex-col">
        <TopNav />
        <JobBar />
        <main className="flex flex-1 flex-col pb-8">{children}</main>
        <div className="crt-overlay" aria-hidden />
        <Toaster theme="dark" position="bottom-right" />
      </body>
    </html>
  );
}
