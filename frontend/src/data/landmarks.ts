/**
 * Pitch spots that are easy to recognise in a TV picture, for the 4-point calibration.
 * "먼 쪽" = the touchline far from the camera (top of the picture), "가까운 쪽" = near the camera.
 */
export interface Landmark {
  id: string;
  name: string;
  x: number;
  y: number;
}

const L = 105;
const W = 68;

export const LANDMARKS: Landmark[] = [
  { id: 'half_far', name: '하프라인 × 먼 쪽 터치라인', x: L / 2, y: 0 },
  { id: 'half_near', name: '하프라인 × 가까운 쪽 터치라인', x: L / 2, y: W },
  { id: 'centre', name: '센터 마크 (경기장 정중앙)', x: L / 2, y: 34 },
  { id: 'circle_far', name: '센터서클 × 하프라인 (먼 쪽)', x: L / 2, y: 34 - 9.15 },
  { id: 'circle_near', name: '센터서클 × 하프라인 (가까운 쪽)', x: L / 2, y: 34 + 9.15 },
  { id: 'lbox_far', name: '왼쪽 페널티 박스 먼 쪽 모서리', x: 16.5, y: 13.84 },
  { id: 'lbox_near', name: '왼쪽 페널티 박스 가까운 쪽 모서리', x: 16.5, y: 54.16 },
  { id: 'lbox_far_goal', name: '왼쪽 페널티 박스 × 골라인 (먼 쪽)', x: 0, y: 13.84 },
  { id: 'lbox_near_goal', name: '왼쪽 페널티 박스 × 골라인 (가까운 쪽)', x: 0, y: 54.16 },
  { id: 'lsix_far', name: '왼쪽 골 에어리어 먼 쪽 모서리', x: 5.5, y: 24.84 },
  { id: 'lsix_near', name: '왼쪽 골 에어리어 가까운 쪽 모서리', x: 5.5, y: 43.16 },
  { id: 'lspot', name: '왼쪽 페널티 스폿', x: 11, y: 34 },
  { id: 'lcorner_far', name: '왼쪽 먼 쪽 코너', x: 0, y: 0 },
  { id: 'lcorner_near', name: '왼쪽 가까운 쪽 코너', x: 0, y: W },
  { id: 'rbox_far', name: '오른쪽 페널티 박스 먼 쪽 모서리', x: L - 16.5, y: 13.84 },
  { id: 'rbox_near', name: '오른쪽 페널티 박스 가까운 쪽 모서리', x: L - 16.5, y: 54.16 },
  { id: 'rbox_far_goal', name: '오른쪽 페널티 박스 × 골라인 (먼 쪽)', x: L, y: 13.84 },
  { id: 'rbox_near_goal', name: '오른쪽 페널티 박스 × 골라인 (가까운 쪽)', x: L, y: 54.16 },
  { id: 'rsix_far', name: '오른쪽 골 에어리어 먼 쪽 모서리', x: L - 5.5, y: 24.84 },
  { id: 'rsix_near', name: '오른쪽 골 에어리어 가까운 쪽 모서리', x: L - 5.5, y: 43.16 },
  { id: 'rspot', name: '오른쪽 페널티 스폿', x: L - 11, y: 34 },
  { id: 'rcorner_far', name: '오른쪽 먼 쪽 코너', x: L, y: 0 },
  { id: 'rcorner_near', name: '오른쪽 가까운 쪽 코너', x: L, y: W },
];

/** Pitch markings as polylines in metres, for drawing over the video. */
export function pitchPolylines(step = 1): Array<Array<[number, number]>> {
  const seg = (x1: number, y1: number, x2: number, y2: number): Array<[number, number]> => {
    const n = Math.max(1, Math.ceil(Math.hypot(x2 - x1, y2 - y1) / step));
    return Array.from({ length: n + 1 }, (_, i) => [x1 + ((x2 - x1) * i) / n, y1 + ((y2 - y1) * i) / n] as [number, number]);
  };
  const circle = (cx: number, cy: number, r: number, a0 = 0, a1 = Math.PI * 2): Array<[number, number]> => {
    const n = Math.max(12, Math.ceil(((a1 - a0) * r) / step));
    return Array.from({ length: n + 1 }, (_, i) => {
      const a = a0 + ((a1 - a0) * i) / n;
      return [cx + r * Math.cos(a), cy + r * Math.sin(a)] as [number, number];
    });
  };
  const out: Array<Array<[number, number]>> = [
    seg(0, 0, L, 0),
    seg(0, W, L, W),
    seg(0, 0, 0, W),
    seg(L, 0, L, W),
    seg(L / 2, 0, L / 2, W),
    circle(L / 2, 34, 9.15),
  ];
  for (const [gx, s] of [[0, 1], [L, -1]] as const) {
    out.push(seg(gx, 13.84, gx + s * 16.5, 13.84), seg(gx + s * 16.5, 13.84, gx + s * 16.5, 54.16), seg(gx + s * 16.5, 54.16, gx, 54.16));
    out.push(seg(gx, 24.84, gx + s * 5.5, 24.84), seg(gx + s * 5.5, 24.84, gx + s * 5.5, 43.16), seg(gx + s * 5.5, 43.16, gx, 43.16));
    const half = Math.acos(5.5 / 9.15);
    out.push(s === 1 ? circle(gx + 11, 34, 9.15, -half, half) : circle(gx - 11, 34, 9.15, Math.PI - half, Math.PI + half));
  }
  return out;
}
