import type { Metadata, Viewport } from "next";
import { Plus_Jakarta_Sans } from "next/font/google";
import "./globals.css";
import { Providers } from "./providers";

const jakarta = Plus_Jakarta_Sans({ subsets: ["latin"], weight: ["300", "400", "500", "600", "700", "800"], variable: "--font-jakarta" });

export const metadata: Metadata = {
  title: "Studio — AI fashion photoshoots",
  description: "On-model product photos from a single Apparel shot, with every colour and detail kept.",
};

// viewport-fit=cover makes env(safe-area-inset-*) report the notch / home-indicator insets; the shells pad for them.
export const viewport: Viewport = { width: "device-width", initialScale: 1, viewportFit: "cover" };

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en" className={jakarta.variable}>
      <body className="min-h-[100dvh] font-sans">
        <Providers>{children}</Providers>
      </body>
    </html>
  );
}
