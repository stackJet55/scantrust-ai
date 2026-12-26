import { cva, type VariantProps } from "class-variance-authority";
import type { ComponentProps } from "react";
import { cn } from "@/lib/utils";

const styles = cva("btn", {
  variants: {
    variant: { primary: "solid", bright: "solid", outline: "outlined", text: "plain" },
  },
  defaultVariants: { variant: "primary" },
});
type Props = ComponentProps<"button"> & VariantProps<typeof styles>;
export function Button({ className, variant, type = "button", ...props }: Props) {
  return <button type={type} className={cn(styles({ variant }), className)} {...props} />;
}
