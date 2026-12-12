import type { Config } from "tailwindcss";

export default {
  // Resolved relative to this file so the class scan works whatever directory the dev server
  // starts in. (No __dirname: Node loads this .ts file as an ES module, where it is undefined.)
  content: { relative: true, files: ["./src/**/*.{ts,tsx}"] },
  theme: {
    extend: {
      colors: {
        ink: { DEFAULT: "#16151a", soft: "#4a4852", mute: "#8a8794" },
        line: "#E2E8F0",
        paper: "#F8FAFC",
        accent: { DEFAULT: "#b4532a", soft: "#f6e9e2" },
        // ShowPic dark studio tokens (namespaced so existing light pages keep their palette)
        sp: {
          bg: "#0B0B0D",
          card: "#1A1B1E",
          inset: "#232428",
          control: "#2E3035",
          text: "#E8EAED",
          text2: "#B9BCC4",
          text3: "#A9ADB6",
          check: "#5E6168",
          apparel: "#F1EFEA",
        },
        "card-border": "#FFFFFF",
      },
      fontFamily: {
        jakarta: ["var(--font-jakarta)", "ui-sans-serif", "system-ui", "sans-serif"],
        sans: ["ui-sans-serif", "system-ui", "-apple-system", "Segoe UI", "Roboto", "Helvetica Neue", "Arial", "sans-serif"],
        display: ["ui-serif", "Georgia", "Cambria", "Times New Roman", "serif"],
      },
      borderRadius: { xl: "14px" },
    },
  },
  plugins: [],
} satisfies Config;
