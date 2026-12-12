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
          bg: "var(--bg-page)",
          card: "var(--card-bg)",
          inset: "var(--surface-inset)",
          control: "var(--card-border)",
          // Context-aware: page colours on the blue background, card colours inside cards.
          text: "var(--tone-1)",
          text2: "var(--tone-2)",
          text3: "var(--tone-2)",
          check: "#5E6168",
          apparel: "#F1EFEA",
          page: "var(--bg-page)",
          onpage: "var(--text-on-page)",
          onpage2: "var(--text-on-page-muted)",
          primary: "var(--text-primary)",
          secondary: "var(--text-secondary)",
          border: "var(--card-border)",
          accent: "var(--accent-active)",
          sidebar: "var(--sidebar-bg)",
          "sidebar-text": "var(--sidebar-text)",
          "sidebar-hover": "var(--sidebar-hover)",
          "sidebar-divider": "var(--sidebar-divider)",
          "sidebar-active": "var(--sidebar-active)",
          "sidebar-active-text": "var(--sidebar-active-text)",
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
