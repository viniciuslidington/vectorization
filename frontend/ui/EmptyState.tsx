import type { ReactNode } from "react";

export function EmptyState({
  icon,
  title,
  description,
  steps,
  primaryAction,
  secondaryAction,
}: {
  icon?: ReactNode;
  title: string;
  description: string;
  steps?: readonly string[];
  primaryAction?: ReactNode;
  secondaryAction?: ReactNode;
}) {
  return (
    <section className="ui-empty-state" aria-label={title}>
      <div className="ui-empty-copy">
        {icon ? <span className="ui-empty-icon" aria-hidden="true">{icon}</span> : null}
        <h2 className="heading-5">{title}</h2>
        <p className="body-3">{description}</p>
      </div>
      {steps && steps.length > 0 ? (
        <ol className="ui-empty-steps">
          {steps.map((step) => (
            <li key={step}>{step}</li>
          ))}
        </ol>
      ) : null}
      {primaryAction || secondaryAction ? (
        <div className="ui-actions">
          {primaryAction}
          {secondaryAction}
        </div>
      ) : null}
    </section>
  );
}
