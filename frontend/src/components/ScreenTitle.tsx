import { useEffect, useRef, type ReactNode } from "react";
import { cn } from "@/lib/utils";

/** Each screen's heading takes focus, so keyboard and screen reader users land on it. */
export function ScreenTitle({ children, className }: { children: ReactNode; className?: string }) {
  const ref = useRef<HTMLHeadingElement>(null);
  useEffect(() => {
    ref.current?.focus({ preventScroll: true });
    window.scrollTo(0, 0);
  }, []);
  return (
    <h1
      ref={ref}
      tabIndex={-1}
      className={cn("text-[clamp(1.875rem,4vw,2.5rem)] leading-tight font-extrabold", className)}
    >
      {children}
    </h1>
  );
}
