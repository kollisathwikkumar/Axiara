export function BrandMark({ size = 22 }: { size?: number }) {
  return (
    // eslint-disable-next-line @next/next/no-img-element -- tiny local transparent PNG emblem used across nav and cards
    <img
      src="/axiara-logo.png"
      alt=""
      width={size}
      height={size}
      aria-hidden="true"
      className="shrink-0 object-contain"
    />
  );
}
