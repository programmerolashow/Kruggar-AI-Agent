import type { Metadata } from "next";
import { Geist, Geist_Mono } from "next/font/google";
import "./globals.css";

const geistSans = Geist({ variable: "--font-geist-sans", subsets: ["latin"] });
const geistMono = Geist_Mono({ variable: "--font-geist-mono", subsets: ["latin"] });

export const metadata: Metadata = {
  title: "Kruggar Control Center",
  description: "Chat with Kruggar, review its tasks, approve actions, and manage memory.",
};

export default function RootLayout({ children }: LayoutProps<"/">) {
  return (
    <html lang="en" className={`${geistSans.variable} ${geistMono.variable} h-full antialiased`}>
      {/* Browser extensions add attributes to <body> before React hydrates (e.g. location="localhost").
          This only covers <body>'s own attributes, not its children. */}
      <body className="flex min-h-full flex-col font-sans" suppressHydrationWarning>{children}</body>
    </html>
  );
}
