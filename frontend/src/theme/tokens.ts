/**
 * Design tokens. Chrome is a quiet graphite ramp; colour lives in the content
 * (team colours on the board and video, the grass of the pitch).
 * Team colours come from the FCY reference (SPEC 3.9), without glows.
 */
export const tokens = {
  // graphite ramp
  sunk: '#0f0f10',
  bg: '#141415',
  card: '#19191b',
  raised: '#232325',
  ink: '#ededed',
  ink2: '#a1a1a6',
  muted: '#85858b',
  hairline: 'rgba(237,237,237,0.08)',
  // accent: chalk-line mint, used for the selection and key figures only
  accent: '#62d6a8',
  // teams
  home: '#22e1ff',
  away: '#ff5d8f',
  // legacy names still used by exporters
  cyan: '#22e1ff',
  pink: '#ff5d8f',
  mint: '#62d6a8',
  text: '#ededed',
  dim: '#85858b',
  board: {
    surround: '#0d1a12',
    grass: '#17402a',
    stripe: '#1a4630',
    pitch: '#17402a',
    markerText: '#0b1510',
    ball: '#ffffff',
  },
  font: '"Pretendard Variable", Pretendard, "Apple SD Gothic Neo", "Noto Sans KR", "Malgun Gothic", system-ui, sans-serif',
  radius: { panel: 16, control: 8, chip: 6 },
} as const;
