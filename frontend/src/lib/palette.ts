import { useCallback, useEffect, useState } from 'react';

export type PaletteId = 'navy' | 'graphite' | 'oxblood' | 'forest';

export type PaletteOption = {
  id: PaletteId;
  label: string;
  hint: string;
  swatch: [string, string];
};

export const PALETTES: PaletteOption[] = [
  { id: 'navy', label: 'Dossier', hint: 'Navy + azul escaneo', swatch: ['#1E3A5F', '#2563EB'] },
  { id: 'graphite', label: 'Taller', hint: 'Grafito + cian', swatch: ['#27313D', '#0E7490'] },
  { id: 'oxblood', label: 'Editorial', hint: 'Vino + ámbar', swatch: ['#4C1D24', '#B45309'] },
  { id: 'forest', label: 'Prensa', hint: 'Verde profundo + turquesa', swatch: ['#14432E', '#0F766E'] },
];

export const PALETTE_STORAGE_KEY = 'pdf-batch-studio:palette';

function isPaletteId(value: string | null): value is PaletteId {
  return PALETTES.some((palette) => palette.id === value);
}

export function resolveInitialPalette(): PaletteId {
  try {
    const stored = localStorage.getItem(PALETTE_STORAGE_KEY);
    if (isPaletteId(stored)) return stored;
  } catch {
    // localStorage puede estar bloqueado.
  }
  return 'graphite';
}

export function applyPalette(id: PaletteId): void {
  document.documentElement.dataset.palette = id;
}

export function usePalette() {
  const [palette, setPalette] = useState<PaletteId>(resolveInitialPalette);

  useEffect(() => { applyPalette(palette); }, [palette]);

  const cycle = useCallback(() => {
    setPalette((current) => {
      const index = PALETTES.findIndex((item) => item.id === current);
      const next = PALETTES[(index + 1) % PALETTES.length].id;
      try { localStorage.setItem(PALETTE_STORAGE_KEY, next); } catch { /* sin persistencia */ }
      return next;
    });
  }, []);

  const option = PALETTES.find((item) => item.id === palette) ?? PALETTES[0];
  return { palette, option, cycle };
}
