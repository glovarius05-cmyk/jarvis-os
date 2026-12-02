interface BrandMarkProps {
  size?: number;
  decorative?: boolean;
  className?: string;
}

export function BrandMark({ size = 32, decorative = false, className = "" }: BrandMarkProps) {
  const safeSize = Math.max(32, size);

  return (
    <svg
      xmlns="http://www.w3.org/2000/svg"
      viewBox="0 0 120 120"
      width={safeSize}
      height={safeSize}
      role={decorative ? undefined : "img"}
      aria-label={decorative ? undefined : "Jarvis OS"}
      aria-hidden={decorative ? true : undefined}
      className={`inline-block shrink-0 select-none ${className}`}
    >
      <path
        d="M97 31 A48 48 0 1 0 108 60"
        fill="none"
        stroke="var(--j-brand)"
        strokeWidth="2.4"
        strokeLinecap="round"
      />
      <circle cx="108" cy="60" r="3.2" fill="var(--j-brand)" />
      <path
        d="M35 36 H83 M71 36 V75 C71 86 63 92 53 92 C42 92 35 84 35 73"
        fill="none"
        stroke="var(--j-accent)"
        strokeWidth="7"
        strokeLinecap="square"
      />
    </svg>
  );
}
