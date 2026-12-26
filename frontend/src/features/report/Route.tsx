import type { Report, TargetView } from "@/api/types";
import { Address } from "@/components/Address";
import { ACCESS, checkStatus } from "@/lib/labels";
import { cn } from "@/lib/utils";

const site = (target: TargetView) => target.registrable_domain ?? target.host;

function headline(report: Report) {
  const from = site(report.original);
  if (!report.final) return `${from} leads to an end we could not confirm`;
  const to = site(report.final);
  return from === to ? `It stays on ${to}` : `${from} leads to ${to}`;
}

/** Every address the link passed through, in order, as inert text. */
export function Route({ report }: { report: Report }) {
  const stops = [
    { target: report.original, sentBy: null as number | null },
    ...report.redirects.map((hop) => ({ target: hop.destination, sentBy: hop.status_code })),
  ];
  const last = stops.length - 1;
  const { accessibility: access } = report;
  // An address can appear twice in a loop. Mark only its latest appearance.
  const confirmed = stops.findLastIndex(
    (stop) => stop.target.target_id === report.last_confirmed?.target_id,
  );

  return (
    <>
      <p className="mb-6 text-xl leading-tight font-bold wrap-anywhere sm:text-2xl">
        <bdi>{headline(report)}</bdi>
      </p>
      <ol>
        {stops.map((stop, index) => {
          const ending = index === last;
          return (
            <li
              key={index}
              className="relative grid grid-cols-[1.25rem_1fr] gap-x-4 pb-6 last:pb-0"
            >
              {!ending && (
                <span
                  aria-hidden
                  className="bg-line absolute top-3 bottom-[-0.75rem] left-[9px] w-0.5"
                />
              )}
              <span
                aria-hidden
                className={cn(
                  "border-ink relative mt-1 size-5 rounded-full border-[3px]",
                  ending && !report.final ? "border-dashed bg-mist" : "bg-mist",
                  ending && report.final && "bg-ink",
                )}
              />
              <div className="min-w-0">
                <Address
                  className="block text-lg leading-snug"
                  address={stop.target.masked}
                  domain={stop.target.registrable_domain}
                />
                <p className="text-quiet">
                  {index === 0
                    ? `The address you ${report.input_type === "image" ? "scanned" : "entered"}`
                    : `Sent here by a ${stop.sentBy} redirect`}
                  {ending &&
                    report.final &&
                    `. Final address: ${ACCESS[access.state].toLowerCase()}${access.status_code ? ` (${access.status_code})` : ""}.`}
                  {ending && !report.final && ". Not confirmed as the final address."}
                  {!report.final && index === confirmed && !ending && ". Last confirmed step."}
                </p>
              </div>
            </li>
          );
        })}
      </ol>
      {!report.final && <p className="bg-mist rounded-xl mt-5 p-4">{report.resolution}</p>}
      {report.policy_blocks.map((block, index) => (
        <p key={index} className="bg-mist rounded-xl mt-3 p-4">
          <strong>{checkStatus(block.status)}: </strong>
          <Address address={block.masked_target} />. {block.reason}
        </p>
      ))}
    </>
  );
}
