/** PHASE_CONFIG shared with the Python engine (shared/phase_config.json). Metres and seconds only. */
import raw from '../../../shared/phase_config.json';

export type PhaseConfig = Omit<typeof raw, '_comment' | 'settled_width_range_m' | 'settled_length_range_m'> & {
  settled_width_range_m: [number, number];
  settled_length_range_m: [number, number];
};

export const PHASE_CONFIG: PhaseConfig = (() => {
  const { _comment, ...rest } = raw as typeof raw & { _comment?: string };
  return rest as unknown as PhaseConfig;
})();

export function phaseConfig(overrides?: Partial<PhaseConfig>): PhaseConfig {
  return { ...PHASE_CONFIG, ...(overrides ?? {}) };
}
