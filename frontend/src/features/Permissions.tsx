import { useId } from "react";
import { Globe2, Network, BookOpenText, Route, Shield, LockKeyhole } from "lucide-react";
import type { DisclosureOption } from "@/api/types";
import { Checkbox } from "@/components/ui/checkbox";

type Props = {
  options: DisclosureOption[];
  allowed: ReadonlySet<string>;
  onChange: (allowed: ReadonlySet<string>) => void;
  disabled?: boolean;
};

const icons = {
  dns_resolution: Network,
  destination_contact: Globe2,
  registration: BookOpenText,
  reputation: Shield,
  local_inspection: LockKeyhole,
  ai_planning: Route,
};

/** One opt-in per disclosure. A new target starts with a fresh selection. */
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
      <ul className="permissions">
        {options.map((option) => {
          const key = option.disclosure_id;
          const Icon = icons[option.check];
          return (
            <li key={key} className={allowed.has(key) ? "granted" : undefined}>
              <Icon aria-hidden className="provider-icon" size={20} />
              <div className="min-w-0">
                <label htmlFor={id + key}>{option.provider_name}</label>
                <div id={id + key + "-detail"} className="text-quiet">
                  <p>{option.purpose}.</p>
                  <p className="scope">
                    Receives: {option.fields.join(", ")}. Site: <bdi>{option.target_scope}</bdi>.
                    {option.essential && " Without this kind of check, the result may be partial."}
                  </p>
                  {!shared && <p>{option.retention_notice}</p>}
                </div>
              </div>
              <Checkbox
                id={id + key}
                checked={allowed.has(key)}
                disabled={disabled}
                aria-describedby={id + key + "-detail"}
                onCheckedChange={(on) => toggle(key, on === true)}
              />
            </li>
          );
        })}
      </ul>
      {shared && (
        <p className="text-quiet mt-4 text-sm flex items-start gap-2">
          <LockKeyhole size={15} aria-hidden className="mt-0.5" />
          {shared}
        </p>
      )}
    </>
  );
}
