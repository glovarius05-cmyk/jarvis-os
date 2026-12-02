import { useTheme } from "../theme/ThemeProvider";

interface BrandLockupProps {
  height?: number;
  decorative?: boolean;
  className?: string;
}

export function BrandLockup({ height = 32, decorative = false, className = "" }: BrandLockupProps) {
  const { resolved } = useTheme();
  const safeHeight = Math.max(32, height);
  const src = resolved === "light" ? "/brand/lockup-light.svg" : "/brand/lockup-dark.svg";

  return (
    <img
      src={src}
      height={safeHeight}
      style={{ height: `${safeHeight}px`, width: "auto" }}
      alt={decorative ? "" : "Jarvis OS"}
      aria-hidden={decorative ? true : undefined}
      className={`inline-block shrink-0 select-none ${className}`}
    />
  );
}
