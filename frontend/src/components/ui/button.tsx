import { cva, type VariantProps } from "class-variance-authority";
import type { ComponentProps } from "react";
import { cn } from "@/lib/utils";

const styles = cva(
  "inline-flex min-h-12 items-center justify-center gap-2 px-5 py-2.5 text-center font-semibold transition-colors disabled:cursor-not-allowed disabled:opacity-60",
  {
    variants: {
      variant: {
        primary: "bg-ink text-white hover:bg-ink-deep",
        bright: "bg-tape text-ink-deep hover:bg-[#ffdc66]",
        outline: "border-2 border-current bg-transparent hover:bg-ink/10",
        text: "min-h-11 px-1 underline underline-offset-4 hover:decoration-2",
      },
    },
    defaultVariants: { variant: "primary" },
  },
);

type Props = ComponentProps<"button"> & VariantProps<typeof styles>;

export function Button({ className, variant, type = "button", ...props }: Props) {
  return <button type={type} className={cn(styles({ variant }), className)} {...props} />;
}
