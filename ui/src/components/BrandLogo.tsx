import { cn } from "@/lib/utils";

// Reusable Z Cloud Voice wordmark (ZCloud Digitech). Theme-aware by default: the dark
// wordmark shows on light surfaces and the light one on dark. Pass `inverse` to force the
// light wordmark on an always-dark surface (e.g. the auth brand panel). Pass `mark` to
// render the square logo mark instead of the full wordmark (e.g. the app sidebar header).
// Height is controlled by the caller via className (e.g. "h-7"); width stays auto.
export const BRAND_NAME = "Z Cloud Voice";
export const BRAND_COMPANY = "ZCloud Digitech";

export function BrandLogo({
  className,
  inverse = false,
  mark = false,
}: {
  className?: string;
  inverse?: boolean;
  mark?: boolean;
}) {
  if (mark) {
    return (
      // eslint-disable-next-line @next/next/no-img-element
      <img src="/zcloud-mark.svg" alt={BRAND_NAME} className={cn("w-auto select-none", className)} />
    );
  }
  if (inverse) {
    return (
      // eslint-disable-next-line @next/next/no-img-element
      <img src="/zcloud-logo-inverse.svg" alt={BRAND_NAME} className={cn("w-auto select-none", className)} />
    );
  }
  return (
    <>
      {/* eslint-disable-next-line @next/next/no-img-element */}
      <img src="/zcloud-logo.svg" alt={BRAND_NAME} className={cn("block w-auto select-none dark:hidden", className)} />
      {/* eslint-disable-next-line @next/next/no-img-element */}
      <img src="/zcloud-logo-inverse.svg" alt={BRAND_NAME} className={cn("hidden w-auto select-none dark:block", className)} />
    </>
  );
}
