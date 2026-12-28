/** @type {import('tailwindcss').Config} */
export default {
  content: ['./index.html', './src/**/*.{ts,tsx}'],
  theme: {
    extend: {
      colors: {
        navy: { DEFAULT: '#14263D', dark: '#0F1C30' },
        surface: { main: '#FFFFFF', sub: '#F5F7FA' },
        ink: { main: '#172033', muted: '#64748B' },
        line: '#E2E8F0',
        brand: {
          blue: '#2563EB',
          green: '#059669',
          red: '#DC2626',
          amber: '#D97706',
          purple: '#7C3AED',
        },
      },
      fontFamily: {
        sans: ['Inter', 'Be Vietnam Pro', 'system-ui', 'sans-serif'],
      },
    },
  },
  plugins: [],
};
