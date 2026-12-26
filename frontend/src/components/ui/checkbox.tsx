import { Check } from "lucide-react";
import { Checkbox as Primitive } from "radix-ui";
import type { ComponentProps } from "react";
import { cn } from "@/lib/utils";

export function Checkbox({ className, ...props }: ComponentProps<typeof Primitive.Root>) {
  return (
    <Primitive.Root className={cn("permission-check", className)} {...props}>
      <Primitive.Indicator>
        <Check aria-hidden className="size-5" strokeWidth={3} />
      </Primitive.Indicator>
    </Primitive.Root>
  );
}
