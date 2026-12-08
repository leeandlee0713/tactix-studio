// Exact FCY design tokens (SPEC 3.9, matched with backend/app/render/styles.json)
export const tokens = {
  bg: '#04060d',
  panel: '#0a101c',
  panel2: '#0e1626',
  line: '#1b2740',
  mint: '#62d6a8',   // 피치 라인, 보조 강조
  cyan: '#22e1ff',   // 홈팀, 주요 버튼·활성 상태
  pink: '#ff5d8f',   // 원정팀, 경고
  text: '#f3f6fb',
  dim: '#8f9bb3',
  bodyDim: '#c5cee0',
  board: {
    bg0: '#070b16',
    bg1: '#03050c',
    pitch: '#0b1320',
    stripe: '#0e1826',
    homeText: '#062230',
    ball: '#ffffff',
  },
  font: '"Space Grotesk", "Pretendard", "Apple SD Gothic Neo", "Noto Sans KR", "Malgun Gothic", system-ui, sans-serif',
  radius: { card: 16, inner: 12, button: 10, chip: 999 },
} as const;
