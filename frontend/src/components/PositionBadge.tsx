import React, { useEffect, useRef, useState } from 'react';
import { getPositionKo } from '../data/positions';

interface PositionBadgeProps {
  position?: string | null;
  shares?: Record<string, number>;
  className?: string;
}

/**
 * English position abbreviation (RB, ST...). Hover shows a tooltip; click/tap opens a small popover
 * with the Korean name and how often the player was in each position (SPEC 8.4).
 */
export const PositionBadge: React.FC<PositionBadgeProps> = ({ position, shares, className = '' }) => {
  const [open, setOpen] = useState(false);
  const ref = useRef<HTMLSpanElement>(null);

  useEffect(() => {
    if (!open) return;
    const onDocClick = (e: MouseEvent) => {
      if (ref.current && !ref.current.contains(e.target as Node)) setOpen(false);
    };
    document.addEventListener('mousedown', onDocClick);
    return () => document.removeEventListener('mousedown', onDocClick);
  }, [open]);

  if (!position) return <span className="text-[12px] text-muted">–</span>;

  const ko = getPositionKo(position);
  const topShares = shares
    ? Object.entries(shares)
        .sort((a, b) => b[1] - a[1])
        .slice(0, 3)
        .map(([pos, val]) => `${pos} ${Math.round(val * 100)}%`)
        .join(' / ')
    : '';

  return (
    <span ref={ref} className={`relative inline-block ${className}`}>
      <button
        type="button"
        title={topShares ? `${ko} · ${topShares}` : ko}
        aria-expanded={open}
        onClick={(e) => {
          e.stopPropagation();
          setOpen((v) => !v);
        }}
        className="inline-flex h-6 min-w-[36px] items-center justify-center rounded-md bg-raised px-1.5 text-[12px] font-medium text-ink transition-colors duration-150 ease-out hover:bg-[#2c2c2f]"
      >
        {position}
      </button>
      {open && (
        <div
          role="dialog"
          aria-label={`${position} position details`}
          className="absolute left-0 z-50 mt-1 w-max max-w-xs rounded-lg border border-line bg-raised px-3 py-2 text-[13px] text-ink shadow-lg"
        >
          <div className="font-medium">{ko}</div>
          {topShares && <div className="mt-0.5 text-[12px] text-ink-2 tabular-nums">{topShares}</div>}
        </div>
      )}
    </span>
  );
};
