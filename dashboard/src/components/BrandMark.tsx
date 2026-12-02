import { useTheme } from "../theme/ThemeProvider";

interface BrandMarkProps {
  size?: number;
  decorative?: boolean;
  className?: string;
}

export function BrandMark({ size = 32, decorative = false, className = "" }: BrandMarkProps) {
  const { resolved } = useTheme();
  const safeSize = Math.max(32, size);
  const src = resolved === "light" ? "/brand/mark-light.svg" : "/brand/mark-dark.svg";

  return (
    <img
      src={src}
      width={safeSize}
      height={safeSize}
      alt={decorative ? "" : "Jarvis OS"}
      aria-hidden={decorative ? true : undefined}
      className={`inline-block shrink-0 select-none ${className}`}
    />
  );
}
