import { Check } from "lucide-react";
import { Checkbox as Primitive } from "radix-ui";
import type { ComponentProps } from "react";
import { cn } from "@/lib/utils";

export function Checkbox({ className, ...props }: ComponentProps<typeof Primitive.Root>) {
  return (
    <Primitive.Root
      className={cn(
        "border-ink data-[state=checked]:bg-ink grid size-6 shrink-0 place-items-center border-2 bg-white text-white",
        className,
      )}
      {...props}
    >
      <Primitive.Indicator>
        <Check aria-hidden className="size-5" strokeWidth={3} />
      </Primitive.Indicator>
    </Primitive.Root>
  );
}
