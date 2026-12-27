/** @type {import('tailwindcss').Config} */
export default {
  content: ["./index.html", "./src/**/*.{js,ts,jsx,tsx}"],
  theme: {
    extend: {
      colors: {
        sage: "#81998E",
        forest: "#304D45",
        rose: "#D2B6B3",
        ivory: "#F8F5F2",
        teal: "#203E45",
        sand: "#E7DDD1",
        charcoal: "#24332F",
        muted: "#687772",
      },
      fontFamily: {
        serif: ['"Instrument Serif"', "Georgia", "serif"],
        sans: ['"DM Sans"', "system-ui", "sans-serif"],
        mono: ['"IBM Plex Mono"', "ui-monospace", "monospace"],
      },
    },
  },
  plugins: [],
};
