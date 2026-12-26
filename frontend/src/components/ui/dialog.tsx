import { Dialog as Primitive } from "radix-ui";
import type { ReactNode } from "react";

type Props = { title: string; description: ReactNode; children: ReactNode };

/** A question that must be answered: it closes through its own buttons, not Escape. */
export function QuestionDialog({ title, description, children }: Props) {
  const stay = (event: Event) => event.preventDefault();
  return (
    <Primitive.Root open>
      <Primitive.Portal>
        <Primitive.Overlay className="veil" />
        <Primitive.Content
          onEscapeKeyDown={stay}
          onPointerDownOutside={stay}
          onInteractOutside={stay}
          className="panel modal consent-modal settle"
        >
          <Primitive.Title className="text-2xl leading-tight font-bold sm:text-3xl">
            {title}
          </Primitive.Title>
          <Primitive.Description asChild>
            <div className="text-quiet mt-2">{description}</div>
          </Primitive.Description>
          {children}
        </Primitive.Content>
      </Primitive.Portal>
    </Primitive.Root>
  );
}
