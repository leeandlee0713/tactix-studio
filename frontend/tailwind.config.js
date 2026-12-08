/** @type {import('tailwindcss').Config} */
export default {
  content: ['./index.html', './src/**/*.{ts,tsx}'],
  theme: {
    extend: {
      colors: {
        sunk: '#0f0f10',
        bg: '#141415',
        card: '#19191b',
        raised: '#232325',
        line: 'rgba(237,237,237,0.08)',
        'line-strong': 'rgba(237,237,237,0.14)',
        ink: '#ededed',
        'ink-2': '#a1a1a6',
        muted: '#85858b',
        accent: '#62d6a8',
        home: '#22e1ff',
        away: '#ff5d8f',
        danger: '#e5484d',
      },
      fontFamily: {
        sans: ['"Pretendard Variable"', 'Pretendard', '"Apple SD Gothic Neo"', '"Noto Sans KR"', '"Malgun Gothic"', 'system-ui', 'sans-serif'],
        mono: ['ui-monospace', 'SFMono-Regular', 'Menlo', 'Consolas', 'monospace'],
      },
      transitionTimingFunction: {
        out: 'cubic-bezier(0.22, 1, 0.36, 1)',
      },
    },
  },
  plugins: [],
};
