import { cn } from "@/lib/utils";

/** Find the part of the host that says who controls the address. */
function split(address: string, domain: string | null | undefined) {
  if (!domain) return null;
  const start = address.indexOf("://") + 1 ? address.indexOf("://") + 3 : 0;
  const tail = address.slice(start).search(/[/?#]/);
  const end = tail === -1 ? address.length : start + tail;
  const at = address.slice(start, end).toLowerCase().lastIndexOf(domain.toLowerCase());
  if (at === -1) return null;
  const from = start + at;
  return [
    address.slice(0, from),
    address.slice(from, from + domain.length),
    address.slice(from + domain.length),
  ];
}

type Props = { address: string; domain?: string | null; className?: string };

/** An address under investigation. Always plain text, never a link. */
export function Address({ address, domain, className }: Props) {
  const parts = split(address, domain);
  return (
    <bdi className={cn("wrap-anywhere", className)}>
      {parts ? (
        <>
          <span className="opacity-75">{parts[0]}</span>
          <strong className="font-extrabold">{parts[1]}</strong>
          <span className="opacity-75">{parts[2]}</span>
        </>
      ) : (
        address
      )}
    </bdi>
  );
}
