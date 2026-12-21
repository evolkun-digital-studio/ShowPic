import { defineConfig, globalIgnores } from "eslint/config";
import nextVitals from "eslint-config-next/core-web-vitals";
import nextTypeScript from "eslint-config-next/typescript";

export default defineConfig([
  ...nextVitals,
  ...nextTypeScript,
  {
    // Next 16 enables these React rules for existing code. Keep the upgrade
    // behavior-preserving; address the flagged state-flow refactors separately.
    rules: {
      "react-hooks/set-state-in-effect": "off",
      "react-hooks/static-components": "off",
    },
  },
  globalIgnores([".next/**", ".next-dev/**", "node_modules/**", "next-env.d.ts"]),
]);
