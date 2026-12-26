import { Dialog as Primitive } from "radix-ui";
import type { ReactNode } from "react";

type Props = { title: string; description: ReactNode; children: ReactNode };

/** A question that must be answered: it closes through its own buttons, not Escape. */
export function QuestionDialog({ title, description, children }: Props) {
  const stay = (event: Event) => event.preventDefault();
  return (
    <Primitive.Root open>
      <Primitive.Portal>
        <Primitive.Overlay className="bg-ink-deep/70 fixed inset-0 z-40" />
        <Primitive.Content
          onEscapeKeyDown={stay}
          onPointerDownOutside={stay}
          onInteractOutside={stay}
          className="settle fixed inset-x-0 bottom-0 z-50 max-h-[92dvh] overflow-y-auto bg-white px-5 pt-5 sm:top-1/2 sm:right-auto sm:bottom-auto sm:left-1/2 sm:w-[min(44rem,94vw)] sm:-translate-1/2 sm:px-8 sm:pt-8"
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
