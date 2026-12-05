import { readFileSync } from 'node:fs';
import path from 'node:path';
import { describe, expect, it } from 'vitest';

describe('reduced motion', () => {
  it('stops spin and pulse when the user prefers reduced motion', () => {
    const css = readFileSync(path.resolve(__dirname, '../../app/globals.css'), 'utf8');
    expect(css).toMatch(
      /@media \(prefers-reduced-motion:\s*reduce\)\s*\{\s*\.animate-spin\s*,\s*\.animate-pulse\s*\{\s*animation:\s*none;?\s*\}/,
    );
  });
});
