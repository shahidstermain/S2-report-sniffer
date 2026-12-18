import type { ReactNode } from "react";
import { AlertTriangle, FileArchive, Info, Loader2, type LucideIcon } from "lucide-react";
import { cn } from "@/lib/utils";

export type StatePanelTone = "loading" | "empty" | "error" | "info";

export interface StatePanelProps {
  tone: StatePanelTone;
  title: ReactNode;
  description?: ReactNode;
  /** Overrides the tone's default icon. */
  icon?: LucideIcon;
  /** Primary/secondary actions rendered under the description. */
  actions?: ReactNode;
  /** Extra content such as a progress bar, rendered between description and actions. */
  children?: ReactNode;
  /** Wraps the panel in a full-viewport centered layout (route-level states). */
  fullScreen?: boolean;
  className?: string;
  testId?: string;
}

function toneIcon(tone: StatePanelTone): LucideIcon {
  switch (tone) {
    case "loading":
      return Loader2;
    case "empty":
      return FileArchive;
    case "error":
      return AlertTriangle;
    case "info":
      return Info;
    default: {
      const exhaustive: never = tone;
      return exhaustive;
    }
  }
}

function toneClasses(tone: StatePanelTone): string {
  switch (tone) {
    case "error":
      return "bg-destructive/10 text-destructive";
    case "loading":
    case "empty":
    case "info":
      return "bg-primary/10 text-primary";
    default: {
      const exhaustive: never = tone;
      return exhaustive;
    }
  }
}

/**
 * Consistent empty / loading / error / info state: icon tile, one-line title,
 * optional help text, optional progress content, and actions.
 */
export default function StatePanel({
  tone,
  title,
  description,
  icon,
  actions,
  children,
  fullScreen = false,
  className,
  testId,
}: StatePanelProps) {
  const Icon = icon ?? toneIcon(tone);
  const panel = (
    <div
      role={tone === "error" ? "alert" : "status"}
      aria-live={tone === "error" ? "assertive" : "polite"}
      aria-busy={tone === "loading" || undefined}
      className={cn(
        "flex w-full flex-col items-center gap-3 rounded-lg border bg-card px-6 py-10 text-center text-card-foreground",
        fullScreen && "max-w-md shadow-lg",
        className,
      )}
      data-testid={testId}
    >
      <span className={cn("flex size-10 items-center justify-center rounded-md", toneClasses(tone))}>
        <Icon className={cn("size-5", tone === "loading" && "animate-spin")} aria-hidden="true" />
      </span>
      <div className="flex max-w-prose flex-col gap-1">
        <p className="text-sm font-semibold text-foreground">{title}</p>
        {description && <div className="text-xs text-muted-foreground">{description}</div>}
      </div>
      {children && <div className="w-full">{children}</div>}
      {actions && <div className="mt-1 flex flex-wrap items-center justify-center gap-2">{actions}</div>}
    </div>
  );

  if (!fullScreen) return panel;
  return <div className="flex min-h-screen items-center justify-center bg-background p-4">{panel}</div>;
}
