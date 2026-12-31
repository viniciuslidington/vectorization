import { CheckIcon } from "@phosphor-icons/react/ssr";

const steps = [
  { key: "upload", label: "Enviar" },
  { key: "edit", label: "Ajustar" },
  { key: "process", label: "Vetorizar" },
  { key: "export", label: "Baixar" },
] as const;

export type WorkflowStep = (typeof steps)[number]["key"];

export function WorkflowProgress({ step, hint }: { step: WorkflowStep; hint: string }) {
  const current = steps.findIndex(({ key }) => key === step);

  return <section className="workflow-progress" aria-label="Etapas da vetorização">
    <ol className="workflow-steps">
      {steps.map(({ key, label }, index) => <li key={key}
        aria-current={key === step ? "step" : undefined} data-complete={index < current}>
        <span className="workflow-step-index" aria-hidden="true">
          {index < current ? <CheckIcon size={16} /> : index + 1}
        </span>
        <span>{label}</span>
      </li>)}
    </ol>
    <p className="caption-2" role="status">
      <span className="ui-sr-only">Etapa {current + 1} de {steps.length}. </span>{hint}
    </p>
  </section>;
}
