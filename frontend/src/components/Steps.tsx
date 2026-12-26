import { Check } from "lucide-react";
const steps = ["Input", "Permissions", "Analysis", "Report"] as const;
export function Steps({ current }: { current: 1 | 2 | 3 }) {
  return (
    <ol className="steps" aria-label="Scan progress">
      {steps.map((step, index) => (
        <li
          key={step}
          aria-current={index === current ? "step" : undefined}
          className={index < current ? "past" : ""}
        >
          <span>
            {index < current ? (
              <Check size={14} strokeWidth={2.5} aria-label="Completed" />
            ) : (
              index + 1
            )}
          </span>
          {step}
        </li>
      ))}
    </ol>
  );
}
