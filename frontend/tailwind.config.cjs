module.exports = {
  content: ["./index.html", "./src/**/*.{js,ts,jsx,tsx}"],
  theme: {
    extend: {
      fontFamily: {
        display: ["var(--font-display)"],
        sans: ["var(--font-sans)"],
        mono: ["var(--font-mono)"],
      },
      spacing: {
        section: "var(--space-section)",
        content: "var(--space-content)",
        card: "var(--space-card)",
        gutter: "var(--space-gutter)",
      },
    },
  },
};
