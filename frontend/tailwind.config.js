/** @type {import('tailwindcss').Config} */
export default {
  content: ['./index.html', './src/**/*.{js,jsx}'],
  theme: {
    extend: {
      fontFamily: {
        sans: ['"Instrument Sans"', 'ui-sans-serif', 'system-ui', '-apple-system', 'Segoe UI', 'Roboto', 'sans-serif'],
      },
      colors: {
        canvas: '#F4F5F7',
        ink: { DEFAULT: '#16202E', soft: '#455064', faint: '#778194' },
        line: { DEFAULT: '#E2E5EA', strong: '#CDD2DA' },
        cobalt: { DEFAULT: '#1E5BD8', dark: '#1748AE', tint: '#EAF0FD' },
        amber: { DEFAULT: '#C98A12', tint: '#FBF3E0' },
        ok: { DEFAULT: '#1A8756', tint: '#E6F4EC' },
        bad: { DEFAULT: '#C0392B', tint: '#FBEAE8' },
      },
      boxShadow: {
        panel: '0 1px 2px rgba(22,32,46,0.05)',
        lift: '0 8px 24px -8px rgba(22,32,46,0.18)',
      },
    },
  },
  plugins: [],
};
