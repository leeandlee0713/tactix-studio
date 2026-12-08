import positionsData from '../../../shared/positions.json';

export interface PositionEntry {
  ko: string;
  en: string;
  group: 'GK' | 'DEF' | 'MID' | 'FWD';
}

export const POSITIONS: Record<string, PositionEntry> = positionsData.positions as Record<string, PositionEntry>;

export function getPositionKo(abbr?: string | null): string {
  if (!abbr) return '';
  return POSITIONS[abbr]?.ko ?? abbr;
}
