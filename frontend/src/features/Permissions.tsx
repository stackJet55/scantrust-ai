import { useId } from "react";
import type { DisclosureOption } from "@/api/types";
import { Checkbox } from "@/components/ui/checkbox";

type Props = {
  options: DisclosureOption[];
  allowed: ReadonlySet<string>;
  onChange: (allowed: ReadonlySet<string>) => void;
  disabled?: boolean;
};

/**
 * One choice per recipient, everything off to begin with (FRD UI-05, PR-05). There is
 * deliberately no "allow all": each recipient needs its own explicit yes.
 */
export function Permissions({ options, allowed, onChange, disabled }: Props) {
  const id = useId();
  const notices = new Set(options.map((option) => option.retention_notice));
  const shared = notices.size === 1 ? options[0]?.retention_notice : null;

  const toggle = (key: string, on: boolean) => {
    const next = new Set(allowed);
    if (on) next.add(key);
    else next.delete(key);
    onChange(next);
  };

  return (
    <>
      <ul className="border-line divide-line divide-y border-y">
        {options.map((option) => {
          const key = option.disclosure_id;
          return (
            <li key={key} className="grid grid-cols-[auto_1fr] gap-x-4 py-4">
              <Checkbox
                id={`${id}-${key}`}
                className="mt-0.5"
                checked={allowed.has(key)}
                disabled={disabled}
                aria-describedby={`${id}-${key}-detail`}
                onCheckedChange={(on) => toggle(key, on === true)}
              />
              <div className="min-w-0">
                <label htmlFor={`${id}-${key}`} className="block text-lg leading-snug font-bold">
                  {option.provider_name}
                </label>
                <div id={`${id}-${key}-detail`}>
                  <p>{option.purpose}.</p>
                  <p className="text-quiet">
                    Receives: {option.fields.join(", ")}. Site:{" "}
                    <bdi className="wrap-anywhere">{option.target_scope}</bdi>.
                    {option.essential && " Without this kind of check, the result may be partial."}
                  </p>
                  {!shared && <p className="text-quiet">{option.retention_notice}</p>}
                </div>
              </div>
            </li>
          );
        })}
      </ul>
      {shared && <p className="text-quiet mt-3">{shared}</p>}
    </>
  );
}
