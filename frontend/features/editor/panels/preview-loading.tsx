export function PreviewLoading({ children }: { children: string }) {
  return <>
    <span className="preview-placeholder" aria-hidden="true" />
    <p role="status" className="caption-2">{children}</p>
  </>;
}
