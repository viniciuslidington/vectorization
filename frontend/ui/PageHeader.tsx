import Link from "next/link";
import { CaretRightIcon } from "@phosphor-icons/react/ssr";
import { Fragment } from "react";
import type { ReactNode } from "react";

export type BreadcrumbItem = {
  label: string;
  href?: string;
};

export function PageHeader({
  title,
  description,
  breadcrumbs,
  actions,
}: {
  title: string;
  description?: string;
  breadcrumbs?: BreadcrumbItem[];
  actions?: ReactNode;
}) {
  return (
    <header className="ui-page-header">
      <div className="ui-page-header-copy">
        {breadcrumbs && breadcrumbs.length > 0 ? (
          <nav className="ui-breadcrumbs" aria-label="Navegação estrutural">
            {breadcrumbs.map((item, index) => (
              <Fragment key={`${item.label}-${index}`}>
                {index > 0 ? <CaretRightIcon size={12} aria-hidden="true" /> : null}
                {item.href ? (
                  <Link href={item.href}>{item.label}</Link>
                ) : (
                  <span aria-current="page">{item.label}</span>
                )}
              </Fragment>
            ))}
          </nav>
        ) : null}
        <h1 className="heading-4">{title}</h1>
        {description ? <p className="body-3">{description}</p> : null}
      </div>
      {actions ? <div className="ui-page-header-actions">{actions}</div> : null}
    </header>
  );
}
