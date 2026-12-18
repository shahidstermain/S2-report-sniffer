import type { ReactNode } from "react";
import { cn } from "@/lib/utils";

export interface SectionHeaderProps {
  title: ReactNode;
  description?: ReactNode;
  /** Small uppercase label above the title. */
  overline?: ReactNode;
  actions?: ReactNode;
  /** Heading level for the title; defaults to h2. */
  as?: "h1" | "h2" | "h3";
  className?: string;
  titleTestId?: string;
}

/** Shared title row for page sections: overline, title, description, right-aligned actions. */
export default function SectionHeader({
  title,
  description,
  overline,
  actions,
  as: Heading = "h2",
  className,
  titleTestId,
}: SectionHeaderProps) {
  return (
    <div className={cn("flex flex-col gap-3 sm:flex-row sm:items-end sm:justify-between", className)}>
      <div className="min-w-0">
        {overline && (
          <p className="text-[10px] font-semibold uppercase tracking-[0.12em] text-muted-foreground">{overline}</p>
        )}
        <Heading
          className={cn(
            "font-semibold tracking-tight text-foreground",
            Heading === "h1" ? "text-xl sm:text-2xl" : Heading === "h2" ? "text-base sm:text-lg" : "text-sm",
          )}
          data-testid={titleTestId}
        >
          {title}
        </Heading>
        {description && <div className="mt-0.5 text-xs text-muted-foreground">{description}</div>}
      </div>
      {actions && <div className="flex flex-wrap items-center gap-2">{actions}</div>}
    </div>
  );
}
