import { describe, expect, it } from 'vitest';
import { frameAt, validateReport } from '../report/validate';
import sampleJson from '../../public/samples/sample_report.json';

const sample: any = structuredClone(sampleJson);

describe('tactical report viewer data', () => {
  it('accepts the bundled sample report', () => {
    const r = validateReport(sample);
    expect(r.errors).toEqual([]);
    expect(r.ok).toBe(true);
  });

  it('rejects a report missing a layer with a Korean message', () => {
    const broken = { ...sample };
    delete broken.layer2_avg_shapes;
    const r = validateReport(broken);
    expect(r.ok).toBe(false);
    expect(r.errors.join(' ')).toMatch(/layer2_avg_shapes/);
  });

  it('interpolates player positions between animation frames', () => {
    const frames = [
      { t: 0, ball: [0, 0], home: [{ id: 'A', x: 10, y: 20, status: 'observed' }], away: [] },
      { t: 1, ball: [10, 10], home: [{ id: 'A', x: 20, y: 40, status: 'observed' }], away: [] },
    ] as any;
    const f = frameAt(frames, 0.5) as any;
    expect(f.home[0].x).toBeCloseTo(15);
    expect(f.home[0].y).toBeCloseTo(30);
    expect(f.ball[0]).toBeCloseTo(5);
  });
});
