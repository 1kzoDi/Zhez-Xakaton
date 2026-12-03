/** @type {import('tailwindcss').Config} */
export default {
  content: ['./index.html', './src/**/*.{js,ts,jsx,tsx}'],
  theme: {
    extend: {
      colors: {
        graphite: {
          950: 'rgb(var(--ylg-bg-950) / <alpha-value>)',
          900: 'rgb(var(--ylg-bg-900) / <alpha-value>)',
          850: 'rgb(var(--ylg-bg-850) / <alpha-value>)',
          800: 'rgb(var(--ylg-bg-800) / <alpha-value>)',
          700: 'rgb(var(--ylg-border-700) / <alpha-value>)',
          600: 'rgb(var(--ylg-border-600) / <alpha-value>)',
        },
        slate: {
          100: 'rgb(var(--ylg-ink-100) / <alpha-value>)',
          200: 'rgb(var(--ylg-ink-200) / <alpha-value>)',
          300: 'rgb(var(--ylg-ink-300) / <alpha-value>)',
          400: 'rgb(var(--ylg-ink-400) / <alpha-value>)',
          500: 'rgb(var(--ylg-ink-500) / <alpha-value>)',
        },
        gov: {
          DEFAULT: 'rgb(var(--ylg-gov) / <alpha-value>)',
          hover: 'rgb(var(--ylg-gov-hover) / <alpha-value>)',
          soft: 'rgb(var(--ylg-gov) / 0.12)',
        },
        brand: {
          DEFAULT: 'rgb(var(--ylg-brand) / <alpha-value>)',
          hover: 'rgb(var(--ylg-brand-hover) / <alpha-value>)',
          muted: 'rgb(var(--ylg-brand) / 0.14)',
        },
        status: {
          resolved: '#10B981',
          detected: '#F59E0B',
          confirmed: '#EF4444',
        },
      },
      fontFamily: {
        sans: ['Inter', 'Segoe UI', 'Roboto', 'system-ui', '-apple-system', 'sans-serif'],
        mono: ['JetBrains Mono', 'Consolas', 'ui-monospace', 'monospace'],
      },
      boxShadow: {
        card: 'var(--ylg-shadow-card)',
        elevated: 'var(--ylg-shadow-elevated)',
      },
    },
  },
  plugins: [],
};
