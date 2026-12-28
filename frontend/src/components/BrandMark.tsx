export function BrandMark({ compact = false }: { compact?: boolean }) {
  return (
    <span className="inline-flex items-center gap-2.5 select-none">
      <svg
        width="26"
        height="26"
        viewBox="0 0 28 28"
        fill="none"
        xmlns="http://www.w3.org/2000/svg"
        aria-hidden="true"
        className="shrink-0"
      >
        <rect x="1" y="1" width="26" height="26" rx="2" stroke="#304D45" strokeWidth="1.5" fill="#F8F5F2" />
        <rect x="5" y="5" width="8" height="18" fill="#81998E" fillOpacity="0.45" />
        <circle cx="16.5" cy="12.5" r="5" stroke="#203E45" strokeWidth="1.5" fill="#D2B6B3" fillOpacity="0.55" />
        <path d="M20 16L23.5 19.5" stroke="#203E45" strokeWidth="1.5" strokeLinecap="square" />
      </svg>
      <span className="flex flex-col leading-none">
        <span className="font-serif text-[22px] tracking-tight text-forest">
          LeadScope
        </span>
        {!compact && (
          <span className="font-mono text-[9px] uppercase tracking-[0.18em] text-muted">
            Company Intelligence
          </span>
        )}
      </span>
    </span>
  );
}
