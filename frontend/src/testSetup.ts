import React from 'react';
import '@testing-library/jest-dom';
import { vi } from 'vitest';

// Prevent Konva from loading Node-only `canvas` native binding under Vitest jsdom
vi.mock('react-konva', () => {
  const Stub = ({ children, ...props }: any) =>
    React.createElement('div', { 'data-testid': props['data-testid'] ?? 'konva-stub' }, children);
  return {
    Stage: Stub,
    Layer: Stub,
    Group: Stub,
    Rect: Stub,
    Circle: Stub,
    Line: Stub,
    Arrow: Stub,
    Text: Stub,
  };
});
