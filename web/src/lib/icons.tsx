// Small stroke icons (24×24 grid), so the console needs no icon dependency.
const PATHS: Record<string, string> = {
  yard: "M3 3h7v7H3z M14 3h7v7h-7z M3 14h7v7H3z M14 14h7v7h-7z",
  crane: "M5 21V6 M19 21V6 M3 6h18 M7 6l2-3h6l2 3 M12 6v6 M10 12h4v4h-4z",
  truck: "M2 7h12v9H2z M14 10h4l3 3v3h-7z M6 19a2 2 0 1 0 0-.01 M17 19a2 2 0 1 0 0-.01",
  ship: "M3 14h18l-2.5 5h-13z M6 14V9h12v5 M10 9V5h4v4",
  box: "M4 7.5 12 3l8 4.5v9L12 21l-8-4.5z M4 7.5l8 4.5 8-4.5 M12 12v9",
  clock: "M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18z M12 7v5l3 2",
  alert: "M12 3 22 20H2z M12 10v4 M12 17v.5",
  pause: "M9 5v14 M15 5v14",
  pin: "M12 16v6 M8 3h8l-1 6 3 4H6l3-4z",
  up: "M12 19V5 M6 11l6-6 6 6",
  snow: "M12 2v20 M3.5 7l17 10 M20.5 7l-17 10",
  x: "M6 6l12 12 M18 6 6 18",
  help: "M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18z M9.6 9.2a2.5 2.5 0 1 1 3.3 2.4c-.6.3-.9.8-.9 1.4v.6 M12 16.6v.4",
  gauge: "M4 17a8 8 0 1 1 16 0 M12 17l4-5",
  shuffle: "M4 8h12l-3-3 M20 16H8l3 3",
  check: "M5 12.5l4.5 4.5L19 7",
  info: "M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18z M12 11v6 M12 7.5v.5",
  score: "M4 20V10 M10 20V4 M16 20v-7 M22 20H2",
  wait: "M6 3h12 M6 21h12 M7 3c0 5 10 6 10 9s-10 4-10 9 M17 3c0 5-10 6-10 9s10 4 10 9",
  block: "M4 4h16v16H4z M4 4l16 16",
  play: "M7 4.5v15l12-7.5z",
  list: "M9 6h11 M9 12h11 M9 18h11 M4 6h.01 M4 12h.01 M4 18h.01",
  eye: "M2 12s3.5-7 10-7 10 7 10 7-3.5 7-10 7S2 12 2 12z M12 9a3 3 0 1 0 0 6 3 3 0 0 0 0-6z",
};

export type IconName = keyof typeof PATHS;

export function Icon({ name, size = 16, className }: { name: IconName; size?: number; className?: string }) {
  return (
    <svg className={`icon ${className ?? ""}`} width={size} height={size} viewBox="0 0 24 24" fill="none"
         stroke="currentColor" strokeWidth={1.8} strokeLinecap="round" strokeLinejoin="round" aria-hidden>
      <path d={PATHS[name]} />
    </svg>
  );
}
