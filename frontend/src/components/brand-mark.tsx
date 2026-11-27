type BrandMarkProps = {
  className?: string;
};

/** Marca propia: hojas apiladas con esquina doblada y muescas de encuadernado. */
export function BrandMark({ className = 'h-5 w-5' }: BrandMarkProps) {
  return (
    <svg
      className={className}
      viewBox="0 0 32 32"
      fill="none"
      aria-hidden="true"
      focusable="false"
    >
      <path
        d="M7.75 5.5h10.5l5.25 5.25v14.5a2.75 2.75 0 0 1-2.75 2.75H7.75A2.75 2.75 0 0 1 5 25.25V8.25A2.75 2.75 0 0 1 7.75 5.5Z"
        stroke="currentColor"
        strokeWidth="1.8"
        strokeLinejoin="round"
      />
      <path
        d="M18.25 5.5v4.5a1.5 1.5 0 0 0 1.5 1.5h3.75"
        stroke="currentColor"
        strokeWidth="1.8"
        strokeLinejoin="round"
      />
      <path
        d="M10 14.5h8.5M10 18.5h8.5M10 22.5h5.5"
        stroke="currentColor"
        strokeWidth="1.6"
        strokeLinecap="round"
        opacity="0.72"
      />
      <path
        d="M3.5 10.25v14.5A3.25 3.25 0 0 0 6.75 28h13"
        stroke="currentColor"
        strokeWidth="1.6"
        strokeLinecap="round"
        opacity="0.45"
      />
    </svg>
  );
}
