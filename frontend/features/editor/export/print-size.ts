const seriesA = [
  ["A0", 841, 1189],
  ["A1", 594, 841],
  ["A2", 420, 594],
  ["A3", 297, 420],
  ["A4", 210, 297],
  ["A5", 148, 210],
  ["A6", 105, 148],
] as const;

export const paperSizes = seriesA.flatMap(([name, short, long]) => {
  const id = name.toLowerCase();
  return [
    { id, name: `${name} retrato`, widthMm: short, heightMm: long },
    { id: `${id}-landscape`, name: `${name} paisagem`, widthMm: long, heightMm: short },
  ];
});

export const paperById = new Map(paperSizes.map((paper) => [paper.id, paper]));
export const defaultPaper = "a2";

type PrintSizePreference = { paper: string; widthMm: number; heightMm: number };
export type PageSizeInput = { paper: string; width: string; height: string };
const storageKey = "logo-vectorization.print-size.v1";
export const centimeters = new Intl.NumberFormat("pt-BR", { maximumFractionDigits: 1 });

export function millimeters(value: string) {
  const scaled = Number(value) * 10;
  const rounded = Math.round(scaled);
  return Math.abs(scaled - rounded) <= 1e-8 ? rounded : NaN;
}

export function sizeLabel(widthMm: number, heightMm: number) {
  return `${centimeters.format(widthMm / 10)} × ${centimeters.format(heightMm / 10)} cm`;
}

export function pageDimensions({ paper, width, height }: PageSizeInput) {
  if (paper === "custom") return { widthMm: millimeters(width), heightMm: millimeters(height) };
  const preset = paperById.get(paper);
  return { widthMm: preset?.widthMm ?? NaN, heightMm: preset?.heightMm ?? NaN };
}

export function isPrintDimension(value: unknown): value is number {
  return typeof value === "number" && Number.isInteger(value) && value >= 10 && value <= 2000;
}

export function readPrintSize(): PrintSizePreference | null {
  try {
    const stored = window.localStorage.getItem(storageKey);
    if (!stored) return null;
    const value: unknown = JSON.parse(stored);
    if (typeof value !== "object" || value === null) return null;
    const { paper, widthMm, heightMm } = value as Record<string, unknown>;
    if (typeof paper !== "string") return null;
    if (paper !== "custom") {
      const preset = paperById.get(paper);
      return preset ? { paper, widthMm: preset.widthMm, heightMm: preset.heightMm } : null;
    }
    return isPrintDimension(widthMm) && isPrintDimension(heightMm)
      ? { paper, widthMm, heightMm }
      : null;
  } catch {
    return null;
  }
}

export function savePrintSize(preference: PrintSizePreference) {
  window.localStorage.setItem(storageKey, JSON.stringify(preference));
}
