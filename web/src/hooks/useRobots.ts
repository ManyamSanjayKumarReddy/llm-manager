import { useEffect } from "react";

/**
 * Tell search engines what to list. Only the public front page may be indexed; sign-in, the
 * dashboard and unknown addresses never are. A private install can keep everything out by building
 * with ``VITE_PRIVATE=true``.
 */
export function useRobots(publicPage: boolean): void {
  useEffect(() => {
    let tag = document.querySelector<HTMLMetaElement>('meta[name="robots"]');
    if (!tag) {
      tag = document.createElement("meta");
      tag.name = "robots";
      document.head.append(tag);
    }
    const listed = publicPage && import.meta.env.VITE_PRIVATE !== "true";
    tag.content = listed ? "index, follow" : "noindex, nofollow";
  }, [publicPage]);
}
