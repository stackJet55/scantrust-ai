import { cn } from "@/lib/utils";

/** Symbols drawn in QR squares inside a finder frame. Each verdict differs in shape. */
const SYMBOLS = {
  risk: ["X.....X", ".X...X.", "..X.X..", "...X...", "..X.X..", ".X...X.", "X.....X"],
  warning: ["...X...", "...X...", "...X...", "...X...", "...X...", ".......", "...X..."],
  question: ["..XXX..", ".X...X.", ".....X.", "....X..", "...X...", ".......", "...X..."],
  ring: ["..XXX..", ".X...X.", "X.....X", "X.....X", "X.....X", ".X...X.", "..XXX.."],
  scanning: ["X.XX.XX", ".XX.X.X", "XX.X.X.", "X.X.XX.", ".XX.X.X", "XX.XX.X", "X.X..XX"],
};

export type Symbol = keyof typeof SYMBOLS;

export function ModuleMark({ symbol, className }: { symbol: Symbol; className?: string }) {
  const cells = SYMBOLS[symbol].flatMap((row, y) =>
    [...row].flatMap((cell, x) => (cell === "X" ? [{ x, y }] : [])),
  );
  return (
    <svg
      aria-hidden
      data-symbol={symbol}
      viewBox="0 0 11 11"
      shapeRendering="crispEdges"
      fill="currentColor"
      className={cn("shrink-0", className)}
    >
      <path d="M0 0h11v11H0zM1 1v9h9V1z" fillRule="evenodd" />
      {cells.map(({ x, y }) => (
        <rect
          key={`${x}-${y}`}
          x={x + 2}
          y={y + 2}
          width={1}
          height={1}
          className={symbol === "scanning" ? "module-scan" : undefined}
          style={
            symbol === "scanning"
              ? { animationDelay: `${((x * 3 + y * 5) % 11) * 0.12}s` }
              : undefined
          }
        />
      ))}
    </svg>
  );
}
