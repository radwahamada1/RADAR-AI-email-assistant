import type { ButtonHTMLAttributes, ReactNode } from "react";

type Variant = "primary" | "secondary" | "danger" | "ghost" | "tonal";

// Gmail / Material 3 buttons: filled (primary), tonal, outlined (secondary), text (ghost).
const VARIANTS: Record<Variant, string> = {
  primary: "bg-signal text-on-signal hover:shadow-[var(--shadow-card)] hover:opacity-95 disabled:opacity-60",
  tonal: "bg-signal-soft text-ink hover:shadow-[var(--shadow-card)] disabled:opacity-60",
  secondary: "border border-border bg-bg text-signal hover:bg-surface-2 disabled:opacity-60",
  danger: "bg-critical text-on-signal hover:opacity-90 disabled:opacity-60",
  ghost: "text-muted hover:text-fg hover:bg-surface disabled:opacity-60",
};

export interface ButtonProps extends ButtonHTMLAttributes<HTMLButtonElement> {
  variant?: Variant;
  icon?: ReactNode;
}

export function Button({ variant = "secondary", icon, className = "", children, ...rest }: ButtonProps) {
  return (
    <button
      type="button"
      className={`inline-flex items-center justify-center gap-1.5 rounded-[var(--radius-control)] px-3 py-1.5 text-[13px] font-medium transition-colors duration-150 disabled:cursor-not-allowed ${VARIANTS[variant]} ${className}`}
      {...rest}
    >
      {icon}
      {children}
    </button>
  );
}
