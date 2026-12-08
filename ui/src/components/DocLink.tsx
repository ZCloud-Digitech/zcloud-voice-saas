import type { AnchorHTMLAttributes } from "react";

/**
 * Anchor to external product documentation. Renders nothing unless a docs base URL is
 * configured (NEXT_PUBLIC_DOCS_URL), so an unconfigured deployment never links anywhere
 * outside Z Cloud Voice.
 */
export function DocLink({ href, children, ...rest }: AnchorHTMLAttributes<HTMLAnchorElement>) {
  if (!href) return null;
  return (
    <a href={href} target="_blank" rel="noopener noreferrer" {...rest}>
      {children}
    </a>
  );
}
