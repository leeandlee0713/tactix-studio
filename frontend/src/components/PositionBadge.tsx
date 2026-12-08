import React, { useEffect, useRef, useState } from 'react';
import { getPositionKo } from '../data/positions';

interface PositionBadgeProps {
  position?: string | null;
  shares?: Record<string, number>;
  className?: string;
}

/**
 * Displays English position abbreviation (RB, ST, etc.).
 * Hover shows tooltip; click/tap opens a small popover with Korean name and position_shares (SPEC 8.4).
 */
export const PositionBadge: React.FC<PositionBadgeProps> = ({ position, shares, className = '' }) => {
  const [open, setOpen] = useState(false);
  const ref = useRef<HTMLSpanElement>(null);

  useEffect(() => {
    if (!open) return;
    const onDocClick = (e: MouseEvent) => {
      if (ref.current && !ref.current.contains(e.target as Node)) {
        setOpen(false);
      }
    };
    document.addEventListener('mousedown', onDocClick);
    return () => document.removeEventListener('mousedown', onDocClick);
  }, [open]);

  if (!position) {
    return <span className="text-dim text-xs">-</span>;
  }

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
        onClick={(e) => {
          e.stopPropagation();
          setOpen((v) => !v);
        }}
        className="px-2 py-0.5 rounded-full text-xs font-semibold bg-[#0e1626] border border-[#1b2740] text-[#22e1ff] hover:border-[#22e1ff] transition cursor-pointer"
      >
        {position}
      </button>
      {open && (
        <div
          role="dialog"
          aria-label={`${position} position details`}
          className="absolute z-50 left-0 mt-1.5 w-max max-w-xs px-3 py-2 rounded-xl bg-[#0a101c] border border-[#22e1ff]/60 shadow-xl text-xs text-[#f3f6fb]"
        >
          <div className="font-semibold text-[#62d6a8]">{ko}</div>
          {topShares && <div className="text-[#c5cee0] mt-0.5">{topShares}</div>}
        </div>
      )}
    </span>
  );
};
