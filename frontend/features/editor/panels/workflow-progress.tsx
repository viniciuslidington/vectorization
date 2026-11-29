import Paper from "@mui/material/Paper";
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

  return <Paper component="section" className="workflow-progress" aria-label="Etapas da vetorização">
    <h2 className="title-3 workflow-title">Etapas da vetorização</h2>
    <ol className="workflow-steps">
      {steps.map(({ key, label }, index) => <li key={key}
        aria-current={key === step ? "step" : undefined} data-complete={index < current}>
        <span className="workflow-step-index" aria-hidden="true">
          {index < current ? <CheckIcon size={16} weight="bold" /> : index + 1}
        </span>
        <span className="caption-1">{label}</span>
      </li>)}
    </ol>
    <p className="workflow-hint caption-2" role="status">
      <strong>Etapa {current + 1} de {steps.length}.</strong> {hint}
    </p>
  </Paper>;
}
