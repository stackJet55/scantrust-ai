import { useCallback, useEffect, useRef, useState } from "react";
import { ApiClient } from "@/api/client";
import type { Health } from "@/api/types";

export type HealthState = "loading" | "unreachable" | Health;

export function useHealth() {
  const [health, setHealth] = useState<HealthState>("loading");
  const [api] = useState(() => new ApiClient());
  const latest = useRef(0);

  const refresh = useCallback(() => {
    const request = ++latest.current;
    api.health().then(
      (result) => request === latest.current && setHealth(result),
      () => request === latest.current && setHealth("unreachable"),
    );
  }, [api]);

  useEffect(refresh, [refresh]);
  return { health, refresh };
}
