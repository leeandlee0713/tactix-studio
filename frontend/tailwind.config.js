/** @type {import('tailwindcss').Config} */
export default {
  content: ['./index.html', './src/**/*.{ts,tsx}'],
  theme: {
    extend: {
      colors: {
        bg: '#04060d',
        panel: '#0a101c',
        panel2: '#0e1626',
        line: '#1b2740',
        mint: '#62d6a8',
        cyan: '#22e1ff',
        pink: '#ff5d8f',
        ink: '#f3f6fb',
        dim: '#8f9bb3',
        bodyDim: '#c5cee0',
      },
      fontFamily: {
        sans: ['"Space Grotesk"', '"Pretendard"', '"Apple SD Gothic Neo"', '"Noto Sans KR"', '"Malgun Gothic"', 'system-ui', 'sans-serif'],
      },
    },
  },
  plugins: [],
};
