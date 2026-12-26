import { CircleAlert, Info } from "lucide-react";
import type { ReactNode } from "react";
import { cn } from "@/lib/utils";

type Props = { tone: "error" | "info"; children: ReactNode; id?: string; className?: string };

export function Message({ tone, children, id, className }: Props) {
  const Icon = tone === "error" ? CircleAlert : Info;
  return (
    <div
      id={id}
      role={tone === "error" ? "alert" : "status"}
      className={cn(
        "message flex items-start gap-3 px-4 py-3",
        tone === "error" ? "text-risk" : "text-ink-deep",
        className,
      )}
    >
      <Icon aria-hidden className="mt-1 size-5 shrink-0" />
      <div className="min-w-0">{children}</div>
    </div>
  );
}
